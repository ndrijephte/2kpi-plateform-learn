from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from django.urls import reverse
from apps.core.models import Parametres
from apps.core.permissions import GROUPE_ADMIN, appliquer_role
from apps.core.test_utils import BaseTest
from apps.formation.models import Formation, Seance


class RolesEtMenusTests(BaseTest):
    def test_tableau_de_bord_par_role(self):
        attendus = {self.admin: "Pilotage de la plateforme", self.form_a: "Espace formateur",
                    self.app_a: "Progression de la formation"}
        for user, texte in attendus.items():
            self.assertContains(self.client_de(user).get("/"), texte)

    def test_pages_admin_refusees_aux_autres_roles(self):
        for user in (self.form_a, self.app_a):
            c = self.client_de(user)
            for url in ("/comptes/utilisateurs/", "/parametres/identite/", "/parametres/quiz/",
                        "/comptes/candidatures/"):
                self.assertEqual(c.get(url).status_code, 403, (user, url))

    def test_groupe_admin_synchronise_avec_le_role(self):
        self.assertTrue(self.admin.groups.filter(name=GROUPE_ADMIN).exists())
        self.assertTrue(self.admin.is_staff)
        self.assertEqual(self.client_de(self.admin).get("/admin/evaluation/quiz/").status_code, 200)
        appliquer_role(self.admin, "formateur")
        self.assertFalse(self.admin.groups.filter(name=GROUPE_ADMIN).exists())
        self.assertFalse(self.admin.is_staff)
        self.assertTrue(Group.objects.filter(name=GROUPE_ADMIN).exists())


class ParametresTests(BaseTest):
    def test_identite_et_logo(self):
        c = self.client_de(self.admin)
        r = c.post("/parametres/identite/", {"nom_plateforme": "Acme", "suffixe": "Academy", "slogan": "x",
                                             "logo": SimpleUploadedFile("logo.png", b"\x89PNG", "image/png")})
        self.assertEqual(r.status_code, 302)
        page = self.client_de(self.app_a).get("/")
        self.assertContains(page, "Acme <em>Academy</em>")
        logo = Parametres.charger().logo.name
        self.assertContains(page, f'src="/media/{logo}"')
        self.assertEqual(self.client.get(f"/media/{logo}").status_code, 200)

    def test_logo_officiel_par_defaut(self):
        """Sans logo déposé, la barre latérale et l'onglet affichent le logo officiel 2KPI."""
        from django.templatetags.static import static  # URL versionnée (manifest) en production
        r = self.client_de(self.app_a).get("/")
        self.assertContains(r, f'src="{static("img/logo-2kpi.png")}"')
        self.assertContains(r, f'href="{static("img/favicon-2kpi.png")}"')

    def test_media_publique_liste_blanche(self):
        for url in ("/media/ressources/x.pdf", "/media/livrables/x.pdf", "/media/prive/x"):
            self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get("/media/parametres/../../.env").status_code, 400)

    def test_fil_ariane_seance(self):
        s = self.m1.seances.first()
        r = self.client_de(self.admin).get(reverse("core:modifier", args=["seance", s.pk]))
        for lien in (reverse("core:parametres"), reverse("core:formations"),
                     reverse("core:formation", args=[self.formation.pk]), reverse("core:module", args=[self.m1.pk])):
            self.assertContains(r, f'href="{lien}"')

    def test_suppression_protegee(self):
        c = self.client_de(self.admin)
        c.post(reverse("core:supprimer", args=["formation", self.formation.pk]))
        self.assertTrue(type(self.formation).objects.filter(pk=self.formation.pk).exists())

    def test_quiz_question_et_import_gift(self):
        c = self.client_de(self.admin)
        c.post("/parametres/quiz/", {"module": self.m2.pk, "titre": "Test S2", "bareme": 20})
        quiz = self.m2.quiz.get(titre="Test S2")
        base = {"choix-TOTAL_FORMS": "4", "choix-INITIAL_FORMS": "0", "choix-MIN_NUM_FORMS": "0",
                "choix-MAX_NUM_FORMS": "1000"}
        url = reverse("core:question_ajouter", args=[quiz.pk])
        r = c.post(url, {**base, "intitule": "Q", "type": "qcm", "choix-0-texte": "A", "choix-1-texte": "B"})
        self.assertContains(r, "au moins une réponse correcte")
        r = c.post(url, {**base, "intitule": "Q", "type": "qcm", "choix-0-texte": "A", "choix-0-correct": "on",
                         "choix-1-texte": "B"})
        self.assertEqual(r.status_code, 302)
        gift = SimpleUploadedFile("q.gift", "::Q:: La Terre est ronde {T}\n".encode(), "text/plain")
        c.post(reverse("core:quiz", args=[quiz.pk]), {"quoi": "gift", "fichier": gift})
        self.assertEqual(quiz.questions.count(), 2)
        # Réponses ajoutées et retirées à la volée : cinq lignes envoyées, une retirée
        q = quiz.questions.get(intitule="Q")
        self.assertEqual(c.get(reverse("core:question", args=[quiz.pk, q.pk])).context["formset"].total_form_count(), 2)
        a, b = q.choix.order_by("id")
        c.post(reverse("core:question", args=[quiz.pk, q.pk]), {
            **base, "choix-TOTAL_FORMS": "5", "choix-INITIAL_FORMS": "2", "intitule": "Q", "type": "qcm",
            "choix-0-id": a.pk, "choix-0-texte": "A", "choix-0-correct": "on",
            "choix-1-id": b.pk, "choix-1-texte": "B", "choix-1-DELETE": "on",
            "choix-2-texte": "C", "choix-3-texte": "D", "choix-3-correct": "on", "choix-4-texte": "E"})
        self.assertEqual(list(q.choix.order_by("id").values_list("texte", "correct")),
                         [("A", True), ("C", False), ("D", True), ("E", False)])
        self.assertEqual(c.get(reverse("core:question_ajouter", args=[quiz.pk])).context["formset"].total_form_count(), 2)


class EnvoiEmailTests(SimpleTestCase):
    """Backend de production : SMTP puis repli sur le sendmail de l'hébergeur."""

    def message(self):
        from django.core.mail import EmailMessage
        return EmailMessage("Sujet", "Corps", "2KPI <no-reply@2kpinnov.org>", ["a@exemple.org"])

    def test_repli_sendmail_si_smtp_en_panne(self):
        from unittest import mock
        from apps.core import mail as m
        with mock.patch.object(m.SmtpBackend, "send_messages", side_effect=ConnectionRefusedError("bloqué")), \
                mock.patch.object(m, "sendmail_disponible", return_value=True), \
                mock.patch.object(m.subprocess, "run") as run, self.assertLogs("apps.mail", "ERROR"):
            self.assertEqual(m.SmtpAvecRepliBackend().send_messages([self.message()]), 1)
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[1:], ["-i", "-f", "no-reply@2kpinnov.org", "--", "a@exemple.org"])
        self.assertIn(b"Subject: Sujet", run.call_args.kwargs["input"])

    def test_sans_sendmail_l_erreur_remonte(self):
        from unittest import mock
        from apps.core import mail as m
        with mock.patch.object(m.SmtpBackend, "send_messages", side_effect=ConnectionRefusedError("bloqué")), \
                mock.patch.object(m, "sendmail_disponible", return_value=False), self.assertLogs("apps.mail"):
            with self.assertRaises(ConnectionRefusedError):
                m.SmtpAvecRepliBackend().send_messages([self.message()])
            self.assertEqual(m.SmtpAvecRepliBackend(fail_silently=True).send_messages([self.message()]), 0)


class ClasseurExcelTests(BaseTest):
    """Paramétrage d'une formation par classeur Excel : export, aperçu, import, duplication."""

    @staticmethod
    def classeur(formation=None, seances=(), modules=(), competences=(), grille=()):
        import io
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "Formation"
        ws.append(["Rubrique", "Valeur"])
        for cle, valeur in (formation or {}).items():
            ws.append([cle, valeur])
        for nom, entetes, lignes in (
                ("Modules", ["Code *", "Titre *", "Ordre"], modules),
                ("Séances", ["Module *", "N°", "Thème", "Jour", "Heure", "Durée (h)", "Mode",
                             "Objectifs d'auto-évaluation"], seances),
                ("Compétences", ["Module *", "Code *", "Libellé *", "Niveau visé"], competences),
                ("Grille d'évaluation", ["Critère *", "Poids (%) *"], grille)):
            f = wb.create_sheet(nom)
            f.append(entetes)
            for l in lignes:
                f.append(list(l))
        tampon = io.BytesIO()
        wb.save(tampon)
        tampon.seek(0)
        tampon.name = "parametrage.xlsx"
        return tampon

    def envoyer(self, fichier, **extra):
        return self.client_de(self.admin).post(reverse("core:formations_import"), {"fichier": fichier, **extra})

    def test_export_reimporte_sans_changement(self):
        import io
        from apps.core.classeur import importer
        r = self.client_de(self.admin).get(reverse("core:formation_excel", args=[self.formation.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertIn("parametrage-formation-geoai-sassandra.xlsx", r["Content-Disposition"])
        rapport = importer(r.content)
        self.assertTrue(rapport.ok, rapport.erreurs)
        self.assertEqual(rapport.nb_changements, 0)
        self.assertEqual(rapport.bilan["Séances"]["inchanges"], 48)
        self.assertEqual(self.client_de(self.admin).get(reverse("core:formation_modele")).status_code, 200)
        from openpyxl import load_workbook
        noms = load_workbook(io.BytesIO(r.content)).sheetnames
        self.assertEqual(noms[:3], ["Mode d'emploi", "Formation", "Modules"])

    def test_nouvelle_formation_apercu_puis_confirmation(self):
        fichier = self.classeur(
            formation={"Titre *": "Python pour la géomatique", "Domaine": "numérique", "Active": "oui"},
            modules=[("p1", "Bases de Python", None), ("P2", "Pandas", None)],
            seances=[("P1", None, "Variables", "mercredi", "8h", "2,5", "présentiel", "Créer une variable; Lire un CSV"),
                     ("P1", None, "Boucles", "Vendredi", "21:30", None, None, ""),
                     ("P2", 1, "DataFrames", None, None, None, "Hybride", "Filtrer\nAgréger")],
            competences=[("P1", "c1.1", "Écrire un script Python", 2)],
            grille=[("Code", 60), ("Rapport", 40)])
        r = self.envoyer(fichier)
        self.assertContains(r, "Nouvelle formation")
        self.assertContains(r, "Confirmer l'import")
        self.assertFalse(Formation.objects.filter(titre="Python pour la géomatique").exists())  # simple aperçu

        r = self.client_de(self.admin).post(reverse("core:formations_import"), {"action": "confirmer"})
        f = Formation.objects.get(titre="Python pour la géomatique")
        self.assertRedirects(r, reverse("core:formation", args=[f.pk]))
        self.assertEqual((f.domaine, f.active), ("Numérique", True))
        self.assertEqual(list(f.modules.values_list("code", "ordre")), [("P1", 1), ("P2", 2)])
        s1, s2 = f.modules.get(code="P1").seances.order_by("ordre")
        self.assertEqual((s1.ordre, s1.jour, s1.heure_debut.strftime("%H:%M"), float(s1.duree_prevue_h), s1.mode),
                         (1, 2, "08:00", 2.5, "presentiel"))
        self.assertEqual(list(s1.objectifs_seance.values_list("libelle", flat=True)),
                         ["Créer une variable", "Lire un CSV"])
        self.assertEqual((s2.ordre, s2.jour, s2.mode), (2, 4, "en_ligne"))  # valeurs par défaut
        self.assertEqual(f.modules.get(code="P2").seances.get().objectifs_seance.count(), 2)
        self.assertEqual(f.modules.get(code="P1").competences.get().code, "C1.1")
        self.assertEqual(f.criteres.count(), 2)

    def test_erreurs_ligne_par_ligne_et_rien_enregistre(self):
        r = self.envoyer(self.classeur(
            formation={"Titre *": "Formation fautive"},
            modules=[("M1", "Un", None)],
            seances=[("M9", 1, "Orpheline", None, None, None, None, ""),
                     ("M1", 1, "Mauvaise heure", "Lundi", "25h", None, None, ""),
                     ("M1", 2, "Mauvais jour", "Lundy", None, None, None, "")],
            grille=[("Seul critère", 50)]))
        self.assertContains(r, "erreurs à corriger")
        self.assertContains(r, "Module M9 introuvable")
        self.assertContains(r, "Heure « 25h » illisible")
        self.assertContains(r, "« Lundy » inconnu")
        self.assertContains(r, "totaliser 100 %")
        self.assertNotContains(r, "Confirmer l'import")
        self.assertFalse(Formation.objects.filter(titre="Formation fautive").exists())

    def test_mise_a_jour_et_retrait_des_absents(self):
        import io
        from openpyxl import load_workbook
        from apps.core.classeur import exporter, importer
        wb = load_workbook(io.BytesIO(exporter(self.formation)))
        ws = wb["Séances"]
        ws["C2"] = "Cadrage GéoAI revu"            # M1 séance 1
        ws.delete_rows(ws.max_row)                # dernière séance (M12 n° 4) retirée du classeur
        tampon = io.BytesIO()
        wb.save(tampon)
        apercu = importer(tampon.getvalue(), retirer_absents=True)
        self.assertEqual((apercu.bilan["Séances"]["modifies"], apercu.bilan["Séances"]["retires"]), (1, 1))
        self.assertEqual(self.m1.seances.get(ordre=1).theme, "Cadrage GéoAI (carte mentale)")  # aperçu seul
        importer(tampon.getvalue(), retirer_absents=False, appliquer=True)
        self.assertEqual(self.m1.seances.get(ordre=1).theme, "Cadrage GéoAI revu")
        self.assertTrue(self.formation.modules.get(code="M12").seances.filter(ordre=4).exists())
        importer(tampon.getvalue(), retirer_absents=True, appliquer=True)
        self.assertFalse(self.formation.modules.get(code="M12").seances.filter(ordre=4).exists())

    def test_fichier_non_excel_refuse(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        r = self.envoyer(SimpleUploadedFile("seances.csv", b"a;b", "text/csv"))
        self.assertContains(r, "Format attendu")
        r = self.envoyer(SimpleUploadedFile("faux.xlsx", b"pas un classeur"))
        self.assertContains(r, "Fichier illisible")

    def test_reserve_a_l_admin(self):
        for url in (reverse("core:formation_excel", args=[self.formation.pk]), reverse("core:formation_modele")):
            self.assertEqual(self.client_de(self.form_a).get(url).status_code, 403)
        self.assertEqual(self.client_de(self.app_a).post(reverse("core:formations_import")).status_code, 403)

    def test_dupliquer_une_formation(self):
        r = self.client_de(self.admin).post(reverse("core:formation_dupliquer", args=[self.formation.pk]))
        copie = Formation.objects.get(titre="Formation GéoAI - Sassandra (copie)")
        self.assertRedirects(r, reverse("core:formation", args=[copie.pk]))
        self.assertEqual((copie.active, copie.catalogue), (False, False))
        self.assertEqual(copie.modules.count(), 12)
        self.assertEqual(Seance.objects.filter(module__formation=copie).count(), 48)
        self.assertEqual(copie.criteres.count(), self.formation.criteres.count())
        self.assertEqual(self.formation.modules.get(code="M1").seances.count(), 4)  # l'original est intact

    def test_module_cree_avec_ses_seances(self):
        r = self.client_de(self.admin).post(reverse("core:formation", args=[self.formation.pk]), {
            "quoi": "module", "code": "m13", "titre": "Projet final", "ordre": 13, "nb_seances": 4})
        m = self.formation.modules.get(code="M13")
        self.assertRedirects(r, reverse("core:module", args=[m.pk]))
        modele = list(self.formation.modules.get(code="M12").seances.values_list("jour", "heure_debut", "mode"))
        self.assertEqual(list(m.seances.values_list("jour", "heure_debut", "mode")), modele)


class VoyantsParametrageTests(BaseTest):
    """Voyants d'état du paramétrage et pages réorganisées en onglets."""

    def test_voyants_formation(self):
        from apps.core.parametrage import formations_avec_bilan, progression, voyants_formation
        f = formations_avec_bilan().get(pk=self.formation.pk)
        etats = {v.libelle: v.etat for v in voyants_formation(f)}
        self.assertEqual(etats["12 modules"], "ok")
        self.assertEqual(etats["48 séances"], "warn")       # séances des semaines 2 à 12 sans thème
        self.assertEqual(etats["Grille"], "ok")
        vide = Formation.objects.create(titre="Vide")
        etats = {v.libelle: v.etat for v in voyants_formation(formations_avec_bilan().get(pk=vide.pk))}
        self.assertEqual((etats["Modules"], etats["Séances"], etats["Objectifs"]), ("ko", "ko", "off"))
        self.assertEqual(etats["Grille"], "warn")           # projet noté (40 %) sans grille
        self.assertEqual(progression(voyants_formation(formations_avec_bilan().get(pk=vide.pk))), 0)

    def test_pages_avec_voyants_et_onglets(self):
        c = self.client_de(self.admin)
        r = c.get(reverse("core:formations"))
        self.assertContains(r, 'class="formation-card')
        self.assertContains(r, "voyant voyant-warn")
        self.assertContains(r, 'id="dlg-import"')
        self.assertContains(c.get(reverse("core:formations") + "?importer=1"), 'id="dlg-import" aria-labelledby="dlg-import-titre" data-ouvrir')
        r = c.get(reverse("core:formation", args=[self.formation.pk]))
        for onglet in ("modules", "informations", "prerequis", "grille"):
            self.assertContains(r, f'aria-controls="{onglet}"')
        self.assertContains(r, "data-total-poids")
        r = c.get(reverse("core:module", args=[self.m2.pk]))
        self.assertContains(r, "Séance sans thème")
        self.assertContains(r, f'href="{reverse("core:module", args=[self.m1.pk])}"')   # module précédent

    def test_enregistrement_revient_sur_l_onglet(self):
        r = self.client_de(self.admin).post(reverse("core:module", args=[self.m1.pk]), {
            "quoi": "competence", "code": "c1.9", "libelle": "Nouvelle compétence", "niveau_vise": 2})
        self.assertRedirects(r, reverse("core:module", args=[self.m1.pk]) + "#competences", fetch_redirect_response=False)
        r = self.client_de(self.admin).post(reverse("core:formation", args=[self.formation.pk]), {
            "quoi": "formation", "titre": "Formation GéoAI - Sassandra", "domaine": "Socle", "mode": "En ligne",
            "active": "on", "seuil_assiduite": 80, "note_minimale": 10, "poids_continu": 50, "poids_projet": 40,
            "poids_soutenance": 20})
        self.assertContains(r, "totaliser 100 %")
        self.assertContains(r, 'aria-controls="informations" data-actif')
