// Preferencia visual únicamente: no guarda datos de sesión ni de trabajadores.
(() => {
    const clave = 'agrokodit-tema';
    const sistema = window.matchMedia('(prefers-color-scheme: dark)');
    const leer = () => { try { const valor = localStorage.getItem(clave); return ['light', 'dark'].includes(valor) ? valor : null; } catch (error) { return null; } };
    function aplicar(tema) {
        document.documentElement.dataset.bsTheme = tema;
        document.querySelectorAll('[data-tema-toggle]').forEach(boton => {
            const oscuro = tema === 'dark';
            boton.setAttribute('aria-checked', String(oscuro));
            boton.setAttribute('aria-label', oscuro ? 'Activar modo claro' : 'Activar modo oscuro');
            boton.title = boton.getAttribute('aria-label');
            const icono = boton.querySelector('i'); if (icono) icono.className = 'bi ' + (oscuro ? 'bi-sun' : 'bi-moon-stars');
        });
        document.dispatchEvent(new CustomEvent('agrokodit-tema', {detail: tema}));
    }
    aplicar(leer() || (sistema.matches ? 'dark' : 'light'));
    document.addEventListener('DOMContentLoaded', () => aplicar(leer() || (sistema.matches ? 'dark' : 'light')));
    document.addEventListener('click', evento => {
        if (!evento.target.closest('[data-tema-toggle]')) return;
        const tema = document.documentElement.dataset.bsTheme === 'dark' ? 'light' : 'dark';
        try { localStorage.setItem(clave, tema); } catch (error) {}
        aplicar(tema);
    });
    if (sistema.addEventListener) sistema.addEventListener('change', () => { if (!leer()) aplicar(sistema.matches ? 'dark' : 'light'); });
    window.addEventListener('storage', evento => { if (evento.key === clave) aplicar(leer() || (sistema.matches ? 'dark' : 'light')); });
})();
