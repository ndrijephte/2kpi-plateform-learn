/* Ressources pédagogiques (ajout groupé et modification) :
   1. la session choisie limite les listes « Séance » et « Module » à sa formation (et aux modules confiés) ;
   2. la détection automatique montre tout de suite le type et le titre déduits du fichier ou du lien
      (mêmes règles que l'enregistrement, apps/core/fichiers.py). */
(function () {
  "use strict";

  /* ---------- 1. Séance / module de la session ---------- */
  var session = document.querySelector("select[data-session]");
  var cibles = document.querySelectorAll("select[data-cible]");

  /* Options d'origine de chaque liste, reconstruites à chaque changement de session (masquer une
     <option> ne marche pas partout, notamment sur Safari) */
  var origines = [];
  cibles.forEach(function (sel) { origines.push(Array.prototype.slice.call(sel.options)); });

  function filtrer() {
    if (!session) return;
    var opt = session.options[session.selectedIndex];
    var formation = opt && opt.value ? opt.getAttribute("data-formation") : "";
    var modules = opt && opt.value ? (opt.getAttribute("data-modules") || "*") : "";
    var autorises = modules === "*" ? null : modules.split(",");
    cibles.forEach(function (sel, i) {
      var choisi = sel.value, visibles = 0;
      sel.innerHTML = "";
      origines[i].forEach(function (o) {
        if (!o.value) {
          o.textContent = formation ? "---------" : "Choisis d'abord la session";
          sel.appendChild(o);
          return;
        }
        var ok = !!formation && o.getAttribute("data-formation") === formation &&
          (!autorises || autorises.indexOf(o.getAttribute("data-module")) >= 0);
        if (ok) { sel.appendChild(o); visibles++; }
      });
      sel.value = Array.prototype.some.call(sel.options, function (o) { return o.value === choisi; }) ? choisi : "";
      sel.disabled = !formation || !visibles;
    });
  }

  if (session) {
    session.addEventListener("change", filtrer);
    filtrer();
    /* Séance OU module : choisir l'un vide l'autre */
    cibles.forEach(function (sel) {
      sel.addEventListener("change", function () {
        if (!sel.value) return;
        cibles.forEach(function (autre) { if (autre !== sel) autre.value = ""; });
      });
    });
    /* Les listes désactivées ne sont pas envoyées : les réactiver à l'envoi */
    var form = session.form;
    if (form) form.addEventListener("submit", function () { cibles.forEach(function (s) { s.disabled = false; }); });
  }

  /* ---------- 2. Détection automatique du type et du titre ---------- */
  var tables = document.getElementById("types-ressource");
  if (!tables) return;
  tables = JSON.parse(tables.textContent);

  function typeFichier(nom) {
    var ext = (nom.split(".").pop() || "").toLowerCase();
    return nom.indexOf(".") < 0 ? "autre" : (tables.extensions[ext] || "autre");
  }
  function hote(url) {
    try { return new URL(/^https?:\/\//i.test(url) ? url : "https://" + url).hostname.replace(/^www\./, ""); }
    catch (e) { return ""; }
  }
  function typeLien(url) {
    var h = hote(url);
    if (!h) return "";
    for (var d in tables.hotes) {
      if (h === d || h.slice(-(d.length + 1)) === "." + d) return tables.hotes[d];
    }
    return "lien";
  }
  function titreFichier(nom) {
    return nom.replace(/^.*[\\/]/, "").replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ").trim();
  }

  function champ(bloc, suffixe) {
    return bloc.querySelector('[name$="' + suffixe + '"]');
  }

  function detecter(bloc) {
    var fichier = champ(bloc, "fichier"), url = champ(bloc, "-url") || champ(bloc, "url"),
        colab = champ(bloc, "colab_url"), type = champ(bloc, "type"), titre = champ(bloc, "titre");
    if (!type) return;
    var nom = fichier && fichier.files && fichier.files[0] ? fichier.files[0].name : "";
    var lien = (url && url.value.trim()) || (colab && colab.value.trim()) || "";
    var t = nom ? typeFichier(nom) : (lien ? typeLien(lien) : "");
    var auto = type.querySelector('option[value=""]');
    if (auto) auto.textContent = t ? "Détection automatique : " + (tables.libelles[t] || t) : "Détection automatique";
    var indice = bloc.querySelector("[data-detection]");
    if (!indice) {
      indice = document.createElement("div");
      indice.className = "help detection";
      indice.setAttribute("data-detection", "");
      indice.setAttribute("aria-live", "polite");
      type.parentNode.appendChild(indice);
    }
    indice.textContent = t && !type.value ? "Type détecté : " + (tables.libelles[t] || t) + "." : "";
    if (titre) {
      var propose = nom ? titreFichier(nom) : (t === "visio" ? "Classe virtuelle" : (lien ? hote(lien) || "Lien" : ""));
      titre.placeholder = propose ? "Vide = « " + propose + " »" : (titre.getAttribute("data-placeholder") || "");
    }
  }

  function bloc(el) {
    return el.closest("[data-doc]") || el.form || document;
  }

  document.querySelectorAll('input[name$="titre"]').forEach(function (t) {
    t.setAttribute("data-placeholder", t.placeholder || "");
  });
  document.addEventListener("change", function (e) {
    if (e.target.matches('input[type=file], input[name$="url"], select[name$="type"]')) detecter(bloc(e.target));
  });
  document.addEventListener("input", function (e) {
    if (e.target.matches('input[name$="url"]')) detecter(bloc(e.target));
  });
  document.querySelectorAll("[data-doc]").forEach(detecter);
  if (!document.querySelector("[data-doc]")) {
    var f = document.querySelector('select[name$="type"]');
    if (f) detecter(bloc(f));
  }
})();
