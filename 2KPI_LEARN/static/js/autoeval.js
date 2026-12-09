/* Auto-évaluation : chaque clic est enregistré tout de suite (fetch), sans recharger la page.
   Sans JavaScript, le formulaire reste utilisable avec son bouton « Enregistrer ». */
(function () {
  "use strict";
  var form = document.querySelector("[data-autoeval]");
  if (!form || !window.fetch) return;
  var bouton = form.querySelector("[data-sans-js]");
  if (bouton) bouton.hidden = true;
  var sauve = form.querySelector("[data-sauve]");
  var minuteur;

  function q(el, sel) { return el.querySelector(sel); }

  function envoyer(fieldset) {
    var donnees = new FormData();
    donnees.append("csrfmiddlewaretoken", q(form, "[name=csrfmiddlewaretoken]").value);
    donnees.append("action", "autoevaluation");
    fieldset.querySelectorAll("input, textarea").forEach(function (c) {
      if ((c.type === "radio" || c.type === "checkbox") && !c.checked) return;
      donnees.append(c.name, c.value);
    });
    fieldset.classList.add("en-envoi");
    // Pas form.action : le champ caché name="action" le masque (le formulaire n'a pas d'attribut action)
    var url = form.getAttribute("action") || location.pathname + location.search;
    return fetch(url, {
      method: "POST", body: donnees, credentials: "same-origin",
      headers: { "X-Requested-With": "fetch", "Accept": "application/json" }
    }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.json();
    }).then(function (rep) {
      if (!rep || !rep.ok) throw new Error("réponse");
      signaler(rep.aide_signalee ? "Ton formateur est prévenu" : "Enregistré");
      try { afficher(rep); } catch (e) { /* l'enregistrement a réussi : seul l'affichage n'a pas suivi */ }
    }).catch(function () {
      signaler("Échec de l'enregistrement : réessaie", true);
    }).then(function () { fieldset.classList.remove("en-envoi"); });
  }

  function signaler(texte, erreur) {
    if (!sauve) return;
    sauve.lastChild.textContent = " " + texte;
    sauve.classList.toggle("erreur", !!erreur);
    sauve.hidden = false;
    clearTimeout(minuteur);
    minuteur = setTimeout(function () { sauve.hidden = true; }, 2600);
  }

  function afficher(rep) {
    var b = rep.bilan;
    q(form, "[data-bilan-evalues]").textContent = b.evalues;
    q(form, "[data-bilan-acquis]").textContent = b.acquis;
    q(form, "[data-bilan-jauge]").style.width = (b.total ? Math.round(100 * b.evalues / b.total) : 0) + "%";
    var v = q(form, "[data-bilan-voyant]");
    v.classList.toggle("voyant-ok", b.complet);
    v.classList.toggle("voyant-warn", !b.complet && b.evalues > 0);
    Object.keys(rep.objectifs).forEach(function (id) {
      var o = rep.objectifs[id], fs = q(form, '[data-objectif="' + id + '"]');
      if (!fs) return;
      var etat = q(fs, "[data-etat]");
      etat.textContent = o.acquis ? "Acquis" : "À retravailler";
      etat.classList.toggle("voyant-ok", o.acquis);
      etat.classList.toggle("voyant-warn", !o.acquis);
      var p = q(fs, "[data-progres]");
      p.hidden = o.progression <= 0;
      q(p, "b").textContent = o.progression;
      q(fs, "[data-modifie]").textContent = o.modifie;
      fs.querySelectorAll("[disabled]").forEach(function (c) { c.disabled = false; });
    });
  }

  form.addEventListener("change", function (e) {
    var fs = e.target.closest("[data-objectif]");
    if (!fs || e.target.tagName === "TEXTAREA") return;
    if (!q(fs, "input[type=radio]:checked")) return;  // un niveau d'abord
    envoyer(fs);
  });
  form.addEventListener("focusout", function (e) {   // note : enregistrée en quittant le champ
    if (e.target.tagName !== "TEXTAREA" || e.target.value === e.target.defaultValue) return;
    var fs = e.target.closest("[data-objectif]");
    if (q(fs, "input[type=radio]:checked")) envoyer(fs).then(function () { e.target.defaultValue = e.target.value; });
  });
  form.addEventListener("click", function (e) {
    var b = e.target.closest("[data-note]");
    if (!b) return;
    var t = q(b.closest("[data-objectif]"), "textarea");
    t.hidden = !t.hidden;
    b.setAttribute("aria-expanded", String(!t.hidden));
    if (!t.hidden) t.focus();
  });
  form.addEventListener("submit", function (e) { e.preventDefault(); });
})();
