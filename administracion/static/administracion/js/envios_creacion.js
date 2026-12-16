/* Solo formularios marcados. No guarda datos, no reenvía y no crea UUID. */
(() => {
    'use strict';
    const estados = new Map();
    const botones = formulario => Array.from(formulario.elements).filter(campo => campo.type === 'submit');
    const clave = formulario => formulario.id || new URL(formulario.action, location.href).pathname;
    const propietario = () => document.body.dataset.qrPropio || document.body.dataset.enviosCuenta || 'publico';
    function animacion() {
        const icono = document.createElement('span'); icono.className = 'spinner-border spinner-border-sm me-2'; icono.setAttribute('aria-hidden', 'true');
        if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) icono.style.animation = 'none';
        return icono;
    }
    function marcar(formulario, estado) {
        const ids = {};
        for (const nombre of ['entrega_uuid', 'operacion_uuid']) {
            const valor = formulario.elements.namedItem(nombre)?.value;
            if (/^[0-9a-f-]{36}$/i.test(valor || '')) ids[nombre] = valor;
        }
        // Solo en esta entrada del historial: estado y UUID, sin RUT, nombres,
        // contraseñas, código de invitación o contenido del formulario.
        try { history.replaceState({...history.state, agroCreacion: {clave: clave(formulario),
            propietario: propietario(), ids, nombre: estado.nombre, valor: estado.valor, cuadrilla: estado.cuadrilla}}, ''); } catch (_) {}
    }
    function aviso(formulario, texto) {
        let nodo = formulario.querySelector('[data-estado-envio]');
        if (!nodo) {
            nodo = document.createElement('p'); nodo.dataset.estadoEnvio = '';
            nodo.className = 'small m-3'; nodo.setAttribute('role', 'status'); nodo.setAttribute('aria-live', 'polite');
            formulario.append(nodo);
        }
        nodo.classList.remove('visually-hidden');
        nodo.textContent = texto;
        return nodo;
    }
    function restaurar(formulario, estado) {
        clearTimeout(estado.reloj);
        estado.botones.forEach(({boton, html, desactivado, ocupado}) => {
            boton.innerHTML = html; boton.disabled = desactivado;
            if (ocupado === null) boton.removeAttribute('aria-busy'); else boton.setAttribute('aria-busy', ocupado);
        });
        if (estado.boton) estado.boton.style.minWidth = estado.ancho;
        estado.accion?.remove();
        if (estado.ocupado === null) formulario.removeAttribute('aria-busy'); else formulario.setAttribute('aria-busy', estado.ocupado);
    }
    function incierto(formulario, texto) {
        const estado = estados.get(formulario); if (!estado) return;
        restaurar(formulario, estado); estado.incierto = true;
        const nodo = aviso(formulario, texto || 'No se pudo confirmar el guardado. Revisa el listado antes de volver a enviar; podría haberse guardado.');
        const ruta = formulario.dataset.revisarEnvio;
        if (ruta) {
            const destino = new URL(ruta, location.href);
            if (destino.origin === location.origin) {
                const enlace = document.createElement('a'); enlace.href = destino.href;
                enlace.textContent = ' Revisar listado'; enlace.className = 'fw-semibold'; nodo.append(enlace);
            }
        }
    }
    function iniciar(formulario, boton, texto, externo = false) {
        if (estados.has(formulario)) return false;
        const campo = ['entrega_uuid', 'operacion_uuid'].find(nombre => /^[0-9a-f-]{36}$/i.test(formulario.elements.namedItem(nombre)?.value || ''));
        const estado = {ocupado: formulario.getAttribute('aria-busy'), botones: [], accion: null, incierto: false,
            nombre: boton?.name || '', valor: boton?.value || '', campo, identidad: campo ? formulario.elements.namedItem(campo).value : null,
            cuadrilla: formulario.elements.namedItem('cuadrilla')?.value || null};
        // Conservar el submitter: desactivar un botón con name/value lo excluye
        // del POST nativo. Los campos y los tokens permanecen habilitados.
        if (!externo && boton?.name && !boton.disabled) {
            estado.accion = document.createElement('input'); estado.accion.type = 'hidden';
            estado.accion.name = boton.name; estado.accion.value = boton.value; formulario.append(estado.accion);
        }
        botones(formulario).forEach(elemento => {
            estado.botones.push({boton: elemento, html: elemento.innerHTML, desactivado: elemento.disabled, ocupado: elemento.getAttribute('aria-busy')});
            elemento.disabled = true;
        });
        if (boton?.tagName === 'BUTTON') {
            // No encoger el control al sustituir el texto por el estado transitorio.
            estado.boton = boton;
            estado.ancho = boton.style.minWidth;
            const ancho = boton.getBoundingClientRect().width;
            if (ancho && !boton.classList.contains('w-100')) boton.style.minWidth = 'min(100%, ' + ancho + 'px)';
            boton.innerHTML = '';
            const icono = animacion();
            const etiqueta = document.createElement('span'); etiqueta.textContent = texto || formulario.dataset.textoEnvio || 'Guardando…';
            boton.append(icono, etiqueta); boton.setAttribute('aria-busy', 'true');
        }
        formulario.setAttribute('aria-busy', 'true');
        const mensaje = aviso(formulario, texto || formulario.dataset.textoEnvio || 'Guardando…');
        mensaje.classList.toggle('visually-hidden', boton?.tagName === 'BUTTON');
        estados.set(formulario, estado);
        if (!externo) marcar(formulario, estado);
        // Un POST tradicional puede continuar en el servidor aunque se corte la
        // conexión. Liberar controles, pero impedir que se repita a ciegas.
        if (!externo) estado.reloj = setTimeout(() => incierto(formulario), 20000);
        return true;
    }
    function finalizar(formulario, mensaje = '') {
        const estado = estados.get(formulario); if (!estado) return;
        restaurar(formulario, estado); estados.delete(formulario); aviso(formulario, mensaje);
    }
    window.AgroEnvios = {iniciar, finalizar, incierto};
    document.addEventListener('submit', evento => {
        const formulario = evento.target;
        if (!formulario.matches('form[data-envio-creacion="tradicional"]')) return;
        const boton = evento.submitter || botones(formulario)[0];
        if (estados.has(formulario)) {
            const estado = estados.get(formulario);
            if (estado.incierto && formulario.dataset.reintentoSeguro === 'si' &&
                estado.identidad && formulario.elements.namedItem(estado.campo)?.value === estado.identidad &&
                (formulario.elements.namedItem('cuadrilla')?.value || null) === estado.cuadrilla &&
                (boton?.name || '') === estado.nombre && (boton?.value || '') === estado.valor) estados.delete(formulario);
            else {
                evento.preventDefault(); evento.stopImmediatePropagation();
                if (estado.incierto) incierto(formulario);
                return;
            }
        }
        if (evento.defaultPrevented) return;
        if (!boton?.formNoValidate && !formulario.checkValidity()) { evento.preventDefault(); formulario.reportValidity(); return; }
        iniciar(formulario, boton, boton?.dataset.textoEnvio);
    });
    window.addEventListener('pageshow', evento => {
        for (const [formulario, estado] of estados) {
            if (evento.persisted) incierto(formulario, 'Volviste a un formulario enviado. Revisa el listado antes de repetir la creación.');
        }
    });
    document.addEventListener('DOMContentLoaded', () => {
        // Las entregas conservan sus bloqueos y acuses especializados. Este
        // adaptador solo añade estado visual, sin tocar botones, campos o UUID.
        const entregas = document.querySelector('form[data-envio-creacion="gestionado"]');
        if (entregas) {
            document.addEventListener('cosecha-registrando', () => {
                entregas.setAttribute('aria-busy', 'true');
                aviso(entregas, 'Registrando entrega…').prepend(animacion());
            });
            for (const nombre of ['cosecha-lista-siguiente', 'cosecha-rechazada']) document.addEventListener(nombre, () => {
                entregas.setAttribute('aria-busy', 'false'); aviso(entregas, '');
            });
        }
        const marca = history.state?.agroCreacion;
        if (marca && marca.propietario === propietario()) {
            const formulario = Array.from(document.querySelectorAll('form[data-envio-creacion="tradicional"]')).find(f => clave(f) === marca.clave);
            if (formulario) {
                for (const nombre of ['entrega_uuid', 'operacion_uuid']) {
                    const campo = formulario.elements.namedItem(nombre), valor = marca.ids?.[nombre];
                    if (campo && /^[0-9a-f-]{36}$/i.test(valor || '')) campo.value = valor;
                }
                const boton = botones(formulario).find(b => (b.name || '') === marca.nombre && (b.value || '') === marca.valor) || botones(formulario)[0];
                iniciar(formulario, boton, '', true);
                estados.get(formulario).cuadrilla = marca.cuadrilla || null;
                incierto(formulario, 'Volviste a un formulario enviado. Revisa el listado antes de repetir la creación.');
            }
        }
        document.querySelectorAll('[data-reabrir-creacion]').forEach(modal => window.bootstrap?.Modal.getOrCreateInstance(modal).show());
    });
})();
