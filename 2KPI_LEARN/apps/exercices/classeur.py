"""Exercices d'une formation par classeur Excel : export (modèle prêt à remplir) et import.

Même principe que le paramétrage de la formation (apps/core/classeur.py), dont ce module reprend la
lecture des cellules, la mise en forme et le rapport d'import :
- feuille « Exercices » : un exercice par ligne, rattaché à un module et, au besoin, à une séance ;
- feuille « Questions » : une question par ligne, rattachée à un exercice par sa référence (EX1…) ;
- feuille « Séances » : rappel des séances de la formation (lecture seule, non importée).

L'import passe par les formulaires de l'interface (mêmes contrôles) ; il est simulé pour l'aperçu,
puis appliqué d'un bloc. Un exercice est reconnu par son « N° plateforme » (rempli à l'export), sinon
par son module et son titre ; une question par sa position dans l'exercice. Un exercice auquel des
apprenants ont déjà répondu reste figé : seule la correction de ses questions est mise à jour.
Les textes mis en forme (consignes, énoncés, corrections) passent en texte brut dans le classeur ;
un texte inchangé garde sa mise en forme d'origine."""
import io
from decimal import Decimal

from django.db import transaction
from django.utils.text import slugify
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font

from apps.core.classeur import (Colonne, Rapport, _Feuille, _donnees, _erreurs_form, _feuille_tableau, _nombre,
                                _norm, _texte)
from apps.core.texte_riche import en_texte
from apps.formation.models import Module, Seance
from .forms import CorrectionSeuleForm, ExerciceForm, QuestionForm
from .models import Choix, Exercice, Question

T = Question.Type
LIBELLES_TYPES = {T.QCM: "Choix multiple", T.VF: "Vrai / Faux", T.COURTE: "Réponse courte",
                  T.NUMERIQUE: "Valeur numérique", T.REDACTION: "Réponse rédigée"}
_TYPES = {_norm(v): v for v in T.values}
_TYPES.update({_norm(l): v for v, l in T.choices})
_TYPES.update({_norm(l): v for v, l in LIBELLES_TYPES.items()})
_TYPES.update({"qcm": T.QCM, "vrai faux": T.VF, "vrai/faux": T.VF, "courte": T.COURTE, "numerique": T.NUMERIQUE,
               "redaction": T.REDACTION, "redigee": T.REDACTION})
_VRAI = {"vrai", "v", "true", "oui", "1"}
_FAUX = {"faux", "f", "false", "non", "0"}


def _type(v):
    t = _texte(v)
    if not t:
        return None
    if _norm(t) in _TYPES:
        return _TYPES[_norm(t)]
    raise ValueError(f"« {t} » inconnu (attendu : {', '.join(LIBELLES_TYPES.values())}).")


def _ref(v):
    return _texte(v).upper().replace(" ", "")


EXERCICES = [
    Colonne("Réf. *", "ref", _ref, largeur=8,
            aide="Repère de l'exercice dans ce classeur (EX1, EX2…) : les questions s'y rattachent."),
    Colonne("Module *", "module", largeur=10, aide="Code du module (voir la feuille Séances)."),
    Colonne("Séance", "seance", _nombre, largeur=9,
            aide="N° de la séance dans le module (feuille Séances). Vide = exercice du module, sans séance."),
    Colonne("Titre *", "titre", largeur=45),
    Colonne("Consignes", "consignes", largeur=60, aide="Affichées à l'apprenant avant les questions."),
    Colonne("N° plateforme", "id", _nombre, largeur=13,
            aide="Rempli à l'export : relie la ligne à l'exercice existant. Laisse vide pour un nouvel exercice."),
]
QUESTIONS = [
    Colonne("Exercice *", "exercice", _ref, largeur=10, aide="Réf. d'un exercice de la feuille Exercices."),
    Colonne("N°", "ordre", _nombre, largeur=6,
            aide="Position de la question dans l'exercice. Vide = à la suite de la ligne précédente."),
    Colonne("Type *", "type", _type, largeur=17, liste=tuple(LIBELLES_TYPES.values()),
            aide="Choix multiple, Vrai / Faux, Réponse courte, Valeur numérique (corrigés automatiquement) "
                 "ou Réponse rédigée (corrigée par le formateur)."),
    Colonne("Énoncé *", "enonce", largeur=55),
    Colonne("Points", "points", _nombre, largeur=8, format="0.##", aide="Barème de la question. Vide = 1."),
    Colonne("Propositions", "propositions", largeur=40,
            aide="Choix multiple : une proposition par ligne (Alt+Entrée) ; une « * » devant chaque bonne "
                 "réponse. Ex. :\n* Bande rouge\nBande verte"),
    Colonne("Bonne réponse", "bonne_reponse", largeur=22,
            aide="Vrai / Faux : Vrai ou Faux. Réponse courte : variantes séparées par « | ». "
                 "Valeur numérique : la valeur (ex. 12,5). Inutile pour les autres types."),
    Colonne("Tolérance (±)", "tolerance", _nombre, largeur=12, aide="Valeur numérique : écart accepté. Vide = 0."),
    Colonne("Correction", "correction", largeur=50, aide="Corrigé ou explication, montré après la date limite."),
]
SEANCES = [
    Colonne("Module", "module", largeur=10),
    Colonne("N°", "ordre", largeur=6),
    Colonne("Thème", "theme", largeur=50),
    Colonne("Semaine", "semaine", largeur=9),
    Colonne("Jour", "jour", largeur=11),
    Colonne("Exercices", "nb", largeur=10),
]


# ---------- Export ----------

def _propositions(q):
    return "\n".join(("* " if c.correct else "") + c.texte for c in q.choix.all())


def _bonne_reponse(q):
    if q.type == T.VF:
        return next(("Vrai" if c.correct == (c.texte == "Vrai") else "Faux" for c in q.choix.all()
                     if c.texte in ("Vrai", "Faux")), "")
    if q.type == T.COURTE:
        return q.reponses_acceptees
    if q.type == T.NUMERIQUE and q.valeur_attendue is not None:
        return float(q.valeur_attendue)
    return ""


def _mode_emploi(ws, formation):
    ws.column_dimensions["A"].width = 110
    lignes = [
        (f"Exercices de la formation « {formation.titre} »", "titre"),
        ("Complète les feuilles Exercices et Questions, puis importe le fichier dans 2KPI Learn : "
         "Paramètres › Formations & séances › (la formation) › Exercices › Importer.", ""),
        ("", ""),
        ("1. Exercices : une ligne par exercice. Donne-lui une référence (EX1, EX2…), le code de son module et, "
         "s'il accompagne une séance, le n° de cette séance (feuille Séances).", ""),
        ("2. Questions : une ligne par question, rattachée à un exercice par sa référence. Selon le type :", ""),
        ("    • Choix multiple : propositions une par ligne dans la cellule (Alt+Entrée), « * » devant les bonnes.", ""),
        ("    • Vrai / Faux : Vrai ou Faux dans « Bonne réponse ».", ""),
        ("    • Réponse courte : variantes acceptées dans « Bonne réponse », séparées par « | » "
         "(casse, accents et espaces ignorés).", ""),
        ("    • Valeur numérique : la valeur dans « Bonne réponse », l'écart accepté dans « Tolérance ».", ""),
        ("    • Réponse rédigée : corrigée par le formateur ; la colonne Correction sert de corrigé.", ""),
        ("3. Séances : rappel des séances de la formation, pour trouver leur n°. Cette feuille n'est pas importée.", ""),
        ("", ""),
        ("Bon à savoir", "titre"),
        ("• Les en-têtes portent une bulle d'aide (survole-les). Les colonnes marquées * sont obligatoires.", ""),
        ("• Rien n'est enregistré avant ta confirmation : l'import affiche d'abord un aperçu et les erreurs, "
         "ligne par ligne.", ""),
        ("• Réimporter un classeur exporté met à jour les exercices, sans doublon (colonne « N° plateforme »). "
         "Pour copier des exercices vers une autre formation, vide cette colonne.", ""),
        ("• Les consignes, énoncés et corrections sont en texte brut ici ; un texte que tu ne modifies pas garde "
         "sa mise en forme dans la plateforme.", ""),
        ("• Un exercice auquel des apprenants ont déjà répondu est figé : seule la correction de ses questions "
         "est mise à jour.", ""),
        ("• Une ligne retirée du classeur n'est supprimée que si tu coches « Retirer ce qui n'est plus dans le "
         "classeur » ; un exercice déjà planifié pour une promotion est toujours conservé. "
         "La planification (promotion, dates) se fait ensuite dans Exercices.", ""),
    ]
    for texte, style in lignes:
        ws.append([texte])
        c = ws.cell(ws.max_row, 1)
        c.alignment = Alignment(wrap_text=True, vertical="top")
        if style == "titre":
            c.font = Font(bold=True, size=13, color="16324A")


def exporter(formation):
    """Classeur des exercices de la formation (modèle vide si elle n'en a pas), en octets."""
    wb = Workbook()
    _mode_emploi(wb.active, formation)
    wb.active.title = "Mode d'emploi"

    exercices = list(Exercice.objects.filter(module__formation=formation).select_related("module", "seance")
                     .prefetch_related("questions__choix")
                     .order_by("module__ordre", "module__code", "seance__ordre", "titre", "pk"))
    refs = {ex.pk: f"EX{n}" for n, ex in enumerate(exercices, 1)}
    codes = list(formation.modules.order_by("ordre", "code").values_list("code", flat=True))
    liste_modules = '"' + ",".join(codes) + '"'
    formules = {"module": liste_modules if codes and len(liste_modules) <= 255 else None}

    _feuille_tableau(wb.create_sheet("Exercices"), EXERCICES, [
        [refs[ex.pk], ex.module.code, ex.seance.ordre if ex.seance else None, ex.titre, en_texte(ex.consignes), ex.pk]
        for ex in exercices], formules)
    _feuille_tableau(wb.create_sheet("Questions"), QUESTIONS, [
        [refs[ex.pk], n, LIBELLES_TYPES[q.type], en_texte(q.enonce), float(q.points),
         _propositions(q) if q.type == T.QCM else "", _bonne_reponse(q),
         float(q.tolerance) if q.type == T.NUMERIQUE and q.tolerance else None, en_texte(q.correction)]
        for ex in exercices for n, q in enumerate(ex.questions.all(), 1)],
        {"exercice": "Exercices!$A$2:$A$500"})
    seances = (Seance.objects.filter(module__formation=formation).select_related("module")
               .prefetch_related("exercices").order_by("module__ordre", "module__code", "ordre"))
    _feuille_tableau(wb.create_sheet("Séances"), SEANCES, [
        [s.module.code, s.ordre, s.theme, s.semaine_effective, s.get_jour_display(), len(s.exercices.all()) or None]
        for s in seances], {})
    wb["Séances"].sheet_properties.tabColor = "B8C4CE"

    tampon = io.BytesIO()
    wb.save(tampon)
    return tampon.getvalue()


def nom_fichier(formation):
    return f"exercices-{slugify(formation.titre)}.xlsx"


# ---------- Import ----------

def _riche(actuel, texte):
    """Texte du classeur, ou texte mis en forme actuel s'il n'a pas changé (la mise en forme est gardée)."""
    return actuel if actuel and en_texte(actuel) == texte.strip() else texte


def _lire_propositions(texte):
    lignes = texte.split("\n")
    if len(lignes) == 1 and ";" in texte:
        lignes = texte.split(";")
    choix = []
    for l in lignes:
        l = l.strip(" \t-•·")
        if not l:
            continue
        correct = l.startswith("*")
        choix.append((l.lstrip("* \t").strip(), correct))
    return [c for c in choix if c[0]]


def _feuille(classeur, nom, colonnes):
    for ws in classeur.worksheets:
        if _norm(ws.title) == _norm(nom):
            return _Feuille(ws, colonnes)
    return None


def _exercices(f, feuille, auteur, rapport):
    """Crée ou met à jour les exercices ; retourne {réf: exercice}, les réfs en erreur et les exercices vus."""
    modules = {m.code: m for m in f.modules.all()}
    seances = {(s.module.code, s.ordre): s for s in Seance.objects.filter(module__formation=f).select_related("module")}
    existants = {ex.pk: ex for ex in Exercice.objects.filter(module__formation=f).select_related("module")}
    par_titre = {}
    for ex in existants.values():
        par_titre.setdefault((ex.module.code, _norm(ex.titre)), []).append(ex)
    qs_modules = Module.objects.filter(formation=f)
    par_ref, en_erreur, vus = {}, set(), set()
    for num, brut in feuille.lignes:
        valeurs = feuille.lire(num, brut, rapport)
        ref = _ref(brut.get("ref"))
        if valeurs is None:
            en_erreur.add(ref)
            continue
        if not ref:
            rapport.erreur(feuille.nom, num, "Référence de l'exercice manquante (EX1, EX2…).")
            continue
        if ref in par_ref or ref in en_erreur:
            rapport.erreur(feuille.nom, num, f"Référence {ref} présente deux fois.")
            continue
        en_erreur.add(ref)  # retirée une fois l'exercice enregistré
        code = (valeurs.get("module") or "").upper()
        if not code:
            rapport.erreur(feuille.nom, num, "Code du module manquant.")
            continue
        if code not in modules:
            rapport.erreur(feuille.nom, num, f"Module {code} introuvable dans cette formation.")
            continue
        m = modules[code]
        if valeurs.get("id"):
            instance = existants.get(int(Decimal(valeurs["id"])))
            if instance is None:
                rapport.erreur(feuille.nom, num, f"N° plateforme {valeurs['id']} inconnu dans cette formation "
                                                 "(exercice supprimé ou d'une autre formation) : vide la cellule "
                                                 "pour créer un nouvel exercice.")
                continue
        else:
            candidats = [ex for ex in par_titre.get((code, _norm(valeurs.get("titre") or "")), []) if ex.pk not in vus]
            instance = candidats[0] if candidats else Exercice(auteur=auteur)
        if instance.pk in vus:
            rapport.erreur(feuille.nom, num, f"L'exercice n° {instance.pk} figure sur deux lignes.")
            continue
        data = _donnees(instance, ["module", "seance", "titre", "consignes"], {"titre": valeurs.get("titre")})
        data["module"] = m.pk
        if "seance" in feuille.presentes:
            n = valeurs.get("seance")
            if n:
                s = seances.get((code, int(Decimal(n))))
                if s is None:
                    rapport.erreur(feuille.nom, num, f"Séance n° {n} introuvable dans le module {code} "
                                                     "(voir la feuille Séances).")
                    continue
                data["seance"] = s.pk
            else:
                data.pop("seance", None)
        elif instance.seance_id and instance.seance.module_id != m.pk:
            data.pop("seance", None)  # module changé : l'ancienne séance ne convient plus
        if "consignes" in feuille.presentes:
            data["consignes"] = _riche(instance.consignes, valeurs.get("consignes") or "")
        form = ExerciceForm(data, instance=instance, modules=qs_modules)
        if not form.is_valid():
            rapport.erreur(feuille.nom, num, _erreurs_form(form))
            continue
        if instance.pk is None:
            rapport.compter("Exercices", "crees")
        elif form.has_changed():
            rapport.compter("Exercices", "modifies")
        else:
            rapport.compter("Exercices", "inchanges")
        ex = form.save() if instance.pk is None or form.has_changed() else instance
        vus.add(ex.pk)
        par_ref[ref] = ex
        en_erreur.discard(ref)
    return par_ref, en_erreur, vus, existants


def _choix_actuels(q):
    return [(c.texte, c.correct) for c in q.choix.all()] if q.pk else []


def _appliquer_choix(q, t, choix, vrai):
    if t == T.QCM:
        if choix != _choix_actuels(q):
            q.choix.all().delete()
            Choix.objects.bulk_create(Choix(question=q, texte=texte, correct=correct, ordre=n)
                                      for n, (texte, correct) in enumerate(choix, 1))
    elif t == T.VF:
        q.choix.exclude(texte__in=["Vrai", "Faux"]).delete()
        Choix.objects.update_or_create(question=q, texte="Vrai", defaults={"correct": vrai, "ordre": 1})
        Choix.objects.update_or_create(question=q, texte="Faux", defaults={"correct": not vrai, "ordre": 2})
    else:
        q.choix.all().delete()


def _questions(feuille, par_ref, en_erreur, rapport, retirer):
    champs = ["type", "enonce", "points", "correction", "reponses_acceptees", "valeur_attendue", "tolerance", "ordre"]
    actuelles, figes, vues, dernier = {}, {}, set(), {}
    for num, brut in feuille.lignes:
        ref = _ref(brut.get("exercice"))
        valeurs = feuille.lire(num, brut, rapport)
        if valeurs is None or ref in en_erreur:
            continue  # l'erreur est déjà signalée (cellule illisible ou exercice en erreur)
        if not ref:
            rapport.erreur(feuille.nom, num, "Référence de l'exercice manquante.")
            continue
        ex = par_ref.get(ref)
        if ex is None:
            rapport.erreur(feuille.nom, num, f"Exercice {ref} introuvable dans la feuille Exercices.")
            continue
        if ex.pk not in actuelles:
            actuelles[ex.pk] = dict(enumerate(ex.questions.prefetch_related("choix"), 1))
            figes[ex.pk] = ex.verrouille
        n = int(Decimal(valeurs["ordre"])) if valeurs.get("ordre") else dernier.get(ref, 0) + 1
        dernier[ref] = n
        if (ref, n) in vues:
            rapport.erreur(feuille.nom, num, f"Question n° {n} de l'exercice {ref} présente deux fois.")
            continue
        vues.add((ref, n))
        q = actuelles[ex.pk].get(n) or Question(exercice=ex)
        if figes[ex.pk] and not q.pk:
            rapport.avertir(feuille.nom, num, f"{ref} « {ex.titre} » : des apprenants ont déjà répondu, "
                                              f"la question n° {n} n'est pas ajoutée.")
            continue
        t = valeurs.get("type") or (q.type if q.pk else None)
        if not t:
            rapport.erreur(feuille.nom, num, "Type de question manquant.")
            continue
        data = _donnees(q, champs, {"type": t, "ordre": n, "points": valeurs.get("points"),
                                    "tolerance": valeurs.get("tolerance")})
        if "tolerance" in feuille.presentes and valeurs.get("tolerance") is None:
            data["tolerance"] = "0"
        if "enonce" in feuille.presentes:
            data["enonce"] = _riche(q.enonce, valeurs.get("enonce") or "")
        if "correction" in feuille.presentes:
            data["correction"] = _riche(q.correction, valeurs.get("correction") or "")
        bonne = valeurs.get("bonne_reponse") if "bonne_reponse" in feuille.presentes else None
        vrai = None
        try:
            if t == T.VF:
                if bonne:
                    if _norm(bonne) not in _VRAI | _FAUX:
                        raise ValueError(f"Bonne réponse : « {bonne} », réponds Vrai ou Faux.")
                    vrai = _norm(bonne) in _VRAI
                elif q.pk and q.type == T.VF:
                    vrai = q.choix.filter(texte="Vrai", correct=True).exists()
                if vrai is not None:
                    data["bonne_reponse_vf"] = "vrai" if vrai else "faux"
            elif t == T.COURTE and bonne is not None:
                data["reponses_acceptees"] = bonne
            elif t == T.NUMERIQUE and bonne is not None:
                data["valeur_attendue"] = _nombre(bonne) or ""
        except ValueError as e:
            message = str(e)
            rapport.erreur(feuille.nom, num, message if message.startswith("Bonne") else f"Bonne réponse : {message}")
            continue
        choix = _choix_actuels(q) if q.type == T.QCM else []
        if t == T.QCM and valeurs.get("propositions"):
            choix = _lire_propositions(valeurs["propositions"])
        if t == T.QCM and (len(choix) < 2 or not any(c for _, c in choix)):
            rapport.erreur(feuille.nom, num, "Choix multiple : au moins deux propositions, dont une bonne "
                                             "(précédée d'une « * »).")
            continue
        if any(len(texte) > 300 for texte, _ in choix):
            rapport.erreur(feuille.nom, num, "Une proposition dépasse 300 caractères.")
            continue
        form = QuestionForm(data, instance=q)
        if not form.is_valid():
            rapport.erreur(feuille.nom, num, _erreurs_form(form))
            continue
        choix_modifies = t == T.QCM and choix != _choix_actuels(q)
        if figes[ex.pk]:  # exercice commencé : seule la correction suit le classeur
            autres = set(form.changed_data) - {"correction"}
            if autres or choix_modifies:
                rapport.avertir(feuille.nom, num, f"{ref} « {ex.titre} » : des apprenants ont déjà répondu, seule "
                                                  f"la correction de la question n° {n} est prise en compte.")
            q.refresh_from_db()  # la validation précédente a modifié l'objet en mémoire : on repart de la base
            form = CorrectionSeuleForm({"correction": data.get("correction", q.correction)}, instance=q)
            form.is_valid()
            if form.has_changed():
                form.save()
                rapport.compter("Questions", "modifies")
            else:
                rapport.compter("Questions", "inchanges")
            continue
        if q.pk and not form.has_changed() and not choix_modifies:
            rapport.compter("Questions", "inchanges")
            continue
        rapport.compter("Questions", "crees" if q.pk is None else "modifies")
        q = form.save()
        _appliquer_choix(q, t, choix, vrai)
    if retirer:
        for ref, ex in par_ref.items():
            questions = actuelles.get(ex.pk)
            if questions is None:  # exercice sans ligne dans la feuille Questions : questions inchangées
                continue
            for n, q in questions.items():
                if (ref, n) in vues:
                    continue
                if figes[ex.pk]:
                    rapport.avertir(feuille.nom, None, f"{ref} question n° {n} conservée : des apprenants ont "
                                                       "déjà répondu.")
                else:
                    q.delete()
                    rapport.compter("Questions", "retires")


def importer(contenu, formation, auteur=None, retirer_absents=False, appliquer=False):
    """Lit le classeur et l'applique aux exercices de la formation, dans une transaction annulée s'il
    s'agit d'un aperçu (appliquer=False) ou si une erreur est relevée. Retourne le Rapport."""
    rapport = Rapport(titre=formation.titre, formation_id=formation.pk)
    try:
        classeur = load_workbook(io.BytesIO(contenu), read_only=True, data_only=True)
        exercices = _feuille(classeur, "Exercices", EXERCICES)
        questions = _feuille(classeur, "Questions", QUESTIONS)
    except ValueError as e:
        rapport.erreur("Classeur", None, str(e))
        return rapport
    except Exception:
        rapport.erreur("Classeur", None, "Fichier illisible : enregistre-le au format Excel (.xlsx).")
        return rapport
    if exercices is None:
        rapport.erreur("Classeur", None, "Feuille « Exercices » introuvable : pars du classeur téléchargeable.")
        return rapport
    if not exercices.lignes:
        rapport.erreur(exercices.nom, None, "Aucun exercice dans la feuille.")
        return rapport

    with transaction.atomic():
        par_ref, en_erreur, vus, existants = _exercices(formation, exercices, auteur, rapport)
        if questions is not None and questions.lignes:
            _questions(questions, par_ref, en_erreur, rapport, retirer_absents)
        for ref, ex in par_ref.items():
            if not ex.questions.exists():
                rapport.avertir(exercices.nom, None, f"{ref} « {ex.titre} » n'a pas encore de question : "
                                                     "à compléter avant de le planifier.")
        if retirer_absents:
            for pk, ex in existants.items():
                if pk in vus:
                    continue
                if ex.planifications.exists():
                    rapport.avertir(exercices.nom, None, f"« {ex.titre} » ({ex.module.code}) conservé : "
                                                         "il est planifié pour une promotion.")
                else:
                    ex.delete()
                    rapport.compter("Exercices", "retires")
        if rapport.erreurs or not appliquer:
            transaction.set_rollback(True)
        else:
            rapport.applique = True
    return rapport
