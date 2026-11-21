// Esqueleto de las gráficas: las tarjetas llevan .eh-cargando solo mientras se cambia la gráfica, desde que Shiny entrega
// el valor nuevo (o se recrea la tarjeta) hasta que todas tienen Plotly montado y llevan ESPERA ms sin cambiar de tamaño
// ni de DOM (estado final). Durante el cálculo del servidor se sigue viendo la gráfica anterior.
// Es una sola carga compartida; los observers solo cuentan mientras dura, así hover/zoom no la reactivan.
(function () {
  const IDS = ["main_plot", "irr_plot"];
  const ESPERA = 80;
  const INICIAL = 1000; // sin ningún cambio del widget en este tiempo (figura idéntica) no hay nada que ocultar
  const TOPE = 5000; // una salida sin datos nunca monta Plotly: no dejar el esqueleto pegado
  const CARGANDO = "eh-cargando";
  const vigiladas = new WeakSet();
  let cargando = false;
  let temporizador = null;
  let inicial = null;
  let tope = null;

  const tarjetas = () => IDS.map((id) => document.getElementById(id)?.closest(".card")).filter(Boolean);
  const montadas = () => tarjetas().every((t) => t.querySelector(".js-plotly-plot .main-svg"));

  function iniciar() {
    if (!cargando) {
      cargando = true;
      tope = setTimeout(terminar, TOPE);
    }
    tarjetas().forEach((t) => t.classList.add(CARGANDO));
    // El Plotly viejo sigue montado al llegar el valor: la calma solo cuenta tras el primer cambio real del widget
    clearTimeout(temporizador);
    clearTimeout(inicial);
    inicial = setTimeout(terminar, INICIAL);
  }

  // Cambio del widget: reinicia la espera de calma
  function calma() {
    clearTimeout(inicial);
    clearTimeout(temporizador);
    temporizador = setTimeout(() => (montadas() ? terminar() : calma()), ESPERA);
  }

  function terminar() {
    clearTimeout(temporizador);
    clearTimeout(inicial);
    clearTimeout(tope);
    cargando = false;
    // Doble frame: el último relayout de Plotly ya está pintado cuando se destapa
    requestAnimationFrame(() => requestAnimationFrame(() => {
      if (!cargando) tarjetas().forEach((t) => t.classList.remove(CARGANDO));
    }));
  }

  function vigilar(el) {
    if (vigiladas.has(el)) return;
    vigiladas.add(el);
    const reiniciar = () => { if (cargando) calma(); };
    new MutationObserver(reiniciar).observe(el, { childList: true, subtree: true });
    new ResizeObserver(reiniciar).observe(el);
    iniciar(); // tarjeta nueva: cubrirla ya
  }

  function buscar() {
    IDS.forEach((id) => { const el = document.getElementById(id); if (el) vigilar(el); });
  }

  document.addEventListener("DOMContentLoaded", () => {
    buscar();
    // ui_graficas_eh recrea las tarjetas (p. ej. al cambiar entre AC y temperaturas)
    new MutationObserver(buscar).observe(document.body, { childList: true, subtree: true });
  });
  $(document).on("shiny:value", (e) => {
    if (IDS.includes(e.target.id)) iniciar();
  });
})();
