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
                        texto.textContent = 'Registros requiere conexión.';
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
// Conservar el selector nativo y mostrar el texto íntegro cuando no cabe.
(() => {
    const campos = document.querySelectorAll('select:not([multiple],[name=trabajador])');
    if (!campos.length) return;
    const medida = document.createElement('canvas').getContext('2d');
    const ayudas = new WeakMap();
    function mostrar(campo) {
        const texto = campo.selectedOptions[0]?.text.trim();
        let ayuda = ayudas.get(campo);
        const css = getComputedStyle(campo);
        medida.font = css.font || css.fontSize + ' ' + css.fontFamily;
        const ancho = campo.clientWidth - parseFloat(css.paddingLeft) - parseFloat(css.paddingRight) - 18;
        if (!campo.value || !texto || !campo.clientWidth || medida.measureText(texto).width <= ancho) {
            ayuda?.remove();
            return;
        }
        if (!ayuda) {
            ayuda = document.createElement('small');
            ayuda.className = 'seleccion-completa';
            ayuda.setAttribute('aria-hidden', 'true');
            ayudas.set(campo, ayuda);
        }
        if (ayuda.textContent !== texto) ayuda.textContent = texto;
        if (!ayuda.isConnected) (campo.closest('.input-group') || campo).after(ayuda);
    }
    if (!medida || !window.ResizeObserver) return;
    // Los filtros de informes y asignaciones pueden repoblar sus opciones.
    const cambios = new MutationObserver(filas => {
        const actualizados = new Set(filas.map(f => f.target.closest?.('select')));
        for (const campo of actualizados) if (campo) mostrar(campo);
    });
    const observer = new ResizeObserver(filas => filas.forEach(f => mostrar(f.target)));
    campos.forEach(campo => {
        observer.observe(campo);
        cambios.observe(campo, {childList: true});
        campo.addEventListener('change', () => mostrar(campo));
        campo.form?.addEventListener('reset', () => requestAnimationFrame(() => mostrar(campo)));
    });
})();
// La lista completa sigue disponible sin módulo y al volver a un filtro histórico.
(() => {
    const modulo = document.querySelector('.actividad #id_modulo');
    const accion = document.querySelector('.actividad #id_accion');
    if (!modulo || !accion) return;
    const geografia = ['crear', 'editar', 'eliminar'];
    const porModulo = {
        predios: geografia, huertos: geografia, cuarteles: geografia,
        observaciones: ['crear', 'editar', 'retirar'],
        personal: ['crear', 'activar', 'desactivar', 'cargo', 'asignar'],
        cuadrillas: ['crear', 'editar'], tarifas: ['tarifa'],
        invitaciones: ['emitir', 'consumir'], jornadas: ['bin', 'cierre'],
        reportes: ['consultar', 'solicitar', 'generar', 'respuesta', 'validar_pdf'],
        sesiones: ['inicio', 'salida']
    };
    function filtrar(cambio) {
        const permitidas = porModulo[modulo.value];
        if (cambio && permitidas && !permitidas.includes(accion.value)) {
            accion.value = '';
            accion.dispatchEvent(new Event('change'));
        }
        for (const opcion of accion.options) {
            opcion.hidden = Boolean(permitidas && opcion.value && !opcion.selected && !permitidas.includes(opcion.value));
            opcion.disabled = opcion.hidden;
        }
    }
    modulo.addEventListener('change', () => filtrar(true));
    window.addEventListener('pageshow', () => filtrar(false));
    filtrar(false);
})();
// Solo navegaciones completas. Las pestañas y los filtros asíncronos tienen estado propio.
(() => {
    const aviso = document.createElement('div');
    aviso.className = 'consulta-en-curso en-proceso';
    aviso.setAttribute('role', 'status');
    let origen;
    function limpiar() {
        origen?.removeAttribute('aria-busy');
        origen = null;
        aviso.remove();
    }
    function mostrar(elemento, evento) {
        if (evento.defaultPrevented) return;
        if (origen === elemento && elemento.tagName === 'A') {
            evento.preventDefault();
            return;
        }
        limpiar();
        origen = elemento;
        elemento.setAttribute('aria-busy', 'true');
        aviso.textContent = elemento.dataset.consulta;
        document.body.append(aviso);
    }
    document.addEventListener('submit', e => {
        if (e.target.matches('form[method=get][data-consulta]')) mostrar(e.target, e);
    });
    document.addEventListener('click', e => {
        const enlace = e.target.closest('a[data-consulta]');
        if (enlace && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey && !e.button) mostrar(enlace, e);
    });
    document.addEventListener('consulta-cuadrilla', e => mostrar(e.target, e));
    window.addEventListener('pageshow', limpiar);
    window.addEventListener('pagehide', limpiar);
    window.navigation?.addEventListener('navigateerror', limpiar);
    document.addEventListener('keydown', e => { if (e.key === 'Escape') limpiar(); });
})();
