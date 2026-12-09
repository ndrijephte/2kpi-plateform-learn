/* Visionneuse intégrée : tout lien [data-apercu] (PDF, image) s'ouvre dans une fenêtre au-dessus de la page.
   Le lien garde son href de téléchargement : sans JavaScript, il télécharge. */
(function () {
  "use strict";
  var d = document.getElementById("visionneuse");
  if (!d || typeof d.showModal !== "function") return;
  var cadre = d.querySelector("[data-visionneuse-cadre]");
  function avecApercu(url) { return url + (url.indexOf("?") < 0 ? "?" : "&") + "apercu=1"; }
  document.addEventListener("click", function (e) {
    var a = e.target.closest("a[data-apercu]");
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    var url = a.getAttribute("href");
    d.querySelector("#visionneuse-titre").textContent = a.dataset.apercu || a.textContent.trim() || "Aperçu";
    d.querySelector("[data-visionneuse-onglet]").href = avecApercu(url);
    d.querySelector("[data-visionneuse-telecharger]").href = url;
    cadre.src = avecApercu(url);
    d.showModal();
  });
  function fermer() { d.close(); }
  d.querySelector("[data-visionneuse-fermer]").addEventListener("click", fermer);
  d.addEventListener("click", function (e) { if (e.target === d) fermer(); });  // clic sur le fond
  d.addEventListener("close", function () { cadre.src = "about:blank"; });
})();
