/* Paramètres : onglets, fenêtres de dialogue, total de la grille d'évaluation en direct.
   Sans JavaScript, tous les panneaux restent affichés les uns sous les autres. */
(function () {
  /* ---------- Onglets (WAI-ARIA tabs, l'ancre d'URL garde l'onglet ouvert) ---------- */
  document.querySelectorAll("[data-onglets]").forEach(function (nav) {
    var onglets = Array.prototype.slice.call(nav.querySelectorAll("[role=tab]"));
    if (!onglets.length) return;
    document.documentElement.classList.add("js-onglets");
    function panneau(o) { return document.getElementById(o.getAttribute("aria-controls")); }
    function montrer(o, focus, memoriser) {
      onglets.forEach(function (x) {
        var actif = x === o;
        x.setAttribute("aria-selected", actif ? "true" : "false");
        x.tabIndex = actif ? 0 : -1;
        panneau(x).hidden = !actif;
      });
      if (focus) o.focus();
      if (memoriser) history.replaceState(null, "", "#" + o.getAttribute("aria-controls"));
    }
    function depuisAncre() {
      var id = decodeURIComponent(location.hash.slice(1));
      return onglets.filter(function (o) { return o.getAttribute("aria-controls") === id; })[0];
    }
    nav.addEventListener("click", function (e) {
      var o = e.target.closest("[role=tab]");
      if (!o) return;
      e.preventDefault();
      montrer(o, false, true);
    });
    nav.addEventListener("keydown", function (e) {
      var i = onglets.indexOf(document.activeElement), n = onglets.length;
      if (i < 0) return;
      var cible = {ArrowRight: (i + 1) % n, ArrowLeft: (i - 1 + n) % n, Home: 0, End: n - 1}[e.key];
      if (cible === undefined) return;
      e.preventDefault();
      montrer(onglets[cible], true, true);
    });
    /* Les voyants et liens « #grille », « #seances »… ouvrent l'onglet correspondant */
    window.addEventListener("hashchange", function () {
      var o = depuisAncre();
      if (o) { montrer(o); nav.scrollIntoView({block: "nearest", behavior: "smooth"}); }
    });
    montrer(depuisAncre() || onglets.filter(function (o) { return o.hasAttribute("data-actif"); })[0] || onglets[0]);
  });

  /* ---------- Fenêtres de dialogue ---------- */
  document.querySelectorAll("[data-dialogue]").forEach(function (b) {
    b.addEventListener("click", function () {
      var d = document.getElementById(b.getAttribute("data-dialogue"));
      if (d && d.showModal) { d.showModal(); var champ = d.querySelector("input:not([type=hidden]),select,textarea"); if (champ) champ.focus(); }
    });
  });
  document.querySelectorAll("dialog.dialogue").forEach(function (d) {
    if (!d.showModal) { d.setAttribute("open", ""); return; }   /* navigateur ancien : affichée dans la page */
    if (d.hasAttribute("data-ouvrir")) d.showModal();
    d.addEventListener("click", function (e) { if (e.target === d) d.close(); });   /* clic sur le voile */
    d.querySelectorAll("[data-fermer]").forEach(function (b) { b.addEventListener("click", function () { d.close(); }); });
  });

  /* ---------- Grille d'évaluation : total des poids en direct ---------- */
  document.querySelectorAll("[data-total-poids]").forEach(function (voyant) {
    var form = voyant.closest("form"), texte = voyant.querySelector("[data-valeur]");
    function maj() {
      var total = 0, lignes = 0;
      form.querySelectorAll("tbody tr").forEach(function (tr) {
        var poids = tr.querySelector("input[name$='-poids']"), libelle = tr.querySelector("input[name$='-libelle']");
        var retire = tr.querySelector("input[name$='-DELETE']");
        if (!poids || !libelle || !libelle.value.trim() || (retire && retire.checked)) return;
        total += parseInt(poids.value, 10) || 0; lignes++;
      });
      var etat = !lignes ? "off" : total === 100 ? "ok" : "ko";
      voyant.className = "voyant voyant-" + etat;
      texte.textContent = total + " %";
      voyant.setAttribute("data-info", !lignes ? "Aucun critère : la note finale se calcule sans projet."
        : total === 100 ? "Les poids totalisent bien 100 %." : "Les poids doivent totaliser 100 % (écart : " + (100 - total) + " %).");
    }
    form.addEventListener("input", maj);
    form.addEventListener("change", maj);
    maj();
  });
})();
