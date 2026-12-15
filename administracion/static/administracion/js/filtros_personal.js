(() => {
    const panel = document.getElementById('personalFiltrosSecundarios');
    if (!panel || !window.matchMedia) return;
    const boton = document.getElementById('personalFiltrosBoton');
    const movil = window.matchMedia('(max-width: 767.98px)');
    let abiertoEnMovil = panel.hasAttribute('data-filtros-activos');
    const ajustar = () => {
        panel.open = !movil.matches || abiertoEnMovil;
        boton.setAttribute('aria-expanded', String(panel.open));
        if (!panel.open && panel.contains(document.activeElement)) boton.focus();
    };
    panel.addEventListener('toggle', () => {
        if (movil.matches) abiertoEnMovil = panel.open;
        boton.setAttribute('aria-expanded', String(panel.open));
    });
    movil.addEventListener('change', ajustar);
    ajustar();
})();
