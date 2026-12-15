/* Los accesos móviles usan las mismas pestañas y acciones de escritorio. */
(() => {
    'use strict';
    document.addEventListener('DOMContentLoaded', () => {
        document.addEventListener('show.bs.offcanvas', evento => {
            if (evento.target.id === 'menuPlanillera') document.getElementById('opcionesJornada').open = true;
        });
        if (document.querySelector('.navegacion-inferior')) document.body.classList.add('con-nav-inferior');
        if (document.querySelector('.secciones-navbar')) document.body.classList.add('con-navbar-secciones');
        const marcar = seccion => document.querySelectorAll('[data-seccion]').forEach(b => {
            if (b.dataset.seccion === seccion) b.setAttribute('aria-current', 'page');
            else b.removeAttribute('aria-current');
        });
        document.addEventListener('click', evento => {
            const boton = evento.target.closest('[data-seccion]');
            if (!boton) return;
            const seccion = boton.dataset.seccion;
            const nav = boton.closest('[data-bines]');
            const tab = document.getElementById(seccion + '-tab');
            if (!tab) {
                if (navigator.onLine) location.assign(seccion === 'registros' ? '/planillera/?pestana=registros' : nav.dataset.bines);
                else {
                    const texto = document.getElementById('textoAvisoJornada');
                    if (texto) {
                        texto.textContent = 'Bines y Registros requieren conexión.';
                        const toast = document.getElementById('avisoJornada');
                        toast.className = 'toast border-0 text-bg-warning';
                        window.bootstrap?.Toast.getOrCreateInstance(toast).show();
                    }
                }
                return;
            }
            window.bootstrap?.Tab.getOrCreateInstance(tab).show();
            marcar(seccion);
        });
        function activar(tab) {
            const titulos = {entregas:'Registro rápido', cuadrillas:'Bines', registros:'Registros'};
            const clave = tab.id.replace('-tab', '');
            if (!Object.hasOwn(titulos, clave)) return;
            marcar(clave);
            document.getElementById('tituloOperacion').textContent = titulos[clave];
            if (document.getElementById('registros-tab')) {
                const url = new URL(location.href);
                if (clave === 'entregas') url.searchParams.delete('pestana');
                else url.searchParams.set('pestana', clave);
                history.replaceState(history.state, '', url);
            }
        }
        document.addEventListener('shown.bs.tab', evento => activar(evento.target));
        const inicial = document.querySelector('.planillera-tabs .active');
        if (inicial) {
            if (new URL(location.href).searchParams.get('pestana') === 'registros' && document.getElementById('registros-tab'))
                window.bootstrap?.Tab.getOrCreateInstance(document.getElementById('registros-tab')).show();
            else activar(inicial);
        }
        function mostrarPanel(grupo, seccion, guardarRuta = false) {
            const paneles = Array.from(document.querySelectorAll('[data-panel]')).filter(p => p.dataset.panelGrupo === grupo);
            if (!paneles.some(p => p.dataset.panel === seccion)) return false;
            paneles.forEach(p => { p.hidden = p.dataset.panel !== seccion; });
            document.querySelectorAll('[data-panel-enlace]').forEach(a => {
                if (a.dataset.panelGrupo !== grupo) return;
                if (a.dataset.panelEnlace === seccion) a.setAttribute('aria-current', 'page');
                else a.removeAttribute('aria-current');
            });
            const filtro = document.querySelector('[name="seccion"]'); if (filtro) filtro.value = seccion;
            if (guardarRuta) {
                const ruta = new URL(location.href);
                if ((ruta.searchParams.get('seccion') || 'resumen') !== seccion) {
                    ruta.searchParams.set('seccion', seccion); history.pushState(null, '', ruta);
                }
            }
            return true;
        }
        const restaurar = () => {
            const seccion = new URL(location.href).searchParams.get('seccion') || 'resumen';
            for (const grupo of ['temporero', 'jefe']) if (!mostrarPanel(grupo, seccion)) mostrarPanel(grupo, 'resumen');
        };
        restaurar(); window.addEventListener('popstate', restaurar);
        document.addEventListener('click', evento => {
            const enlace = evento.target.closest('[data-panel-enlace]');
            if (!enlace || evento.ctrlKey || evento.metaKey || evento.shiftKey || evento.altKey || evento.button > 0) return;
            if (!mostrarPanel(enlace.dataset.panelGrupo, enlace.dataset.panelEnlace, true)) return;
            evento.preventDefault();
            const menu = enlace.closest('.offcanvas'); if (menu) window.bootstrap?.Offcanvas.getInstance(menu)?.hide();
        });
    });
})();
