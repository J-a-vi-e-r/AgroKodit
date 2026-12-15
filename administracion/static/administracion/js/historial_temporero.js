/* Navegación propia sin caché monetaria; los enlaces siguen funcionando sin JS. */
(() => {
    'use strict';
    const raiz = document.getElementById('historialTemporero');
    if (!raiz || !window.fetch || !window.AbortController) return;
    const calendario = document.getElementById('contenedorCalendarioHistorial');
    const grafico = document.getElementById('contenedorGraficoHistorial');
    const detalle = document.getElementById('contenedorDetalleHistorial');
    const estado = document.getElementById('estadoHistorial');
    const texto = document.getElementById('textoEstadoHistorial');
    const carga = document.getElementById('cargaHistorial');
    const reintentar = document.getElementById('reintentarHistorial');
    const ruta = new URL(raiz.dataset.url, location.origin);
    let version = 0, controlador = null, ultimoDestino = null;

    function destino(valor) {
        const url = new URL(valor, location.href);
        if (url.origin !== location.origin || url.pathname !== ruta.pathname) return null;
        url.hash = '';
        return url;
    }

    function marcarFecha(fecha, conCosecha) {
        calendario.querySelectorAll('a[data-fecha]').forEach(enlace => {
            const elegido = enlace.dataset.fecha === fecha;
            enlace.classList.toggle('seleccionado', elegido);
            enlace.removeAttribute('aria-current');
            enlace.querySelector('.marca-seleccion')?.remove();
            let etiqueta = enlace.getAttribute('aria-label').replace(/\. Seleccionado/g, '');
            if (elegido) {
                enlace.setAttribute('aria-current', 'true');
                const icono = document.createElement('i');
                icono.className = 'bi bi-check-circle-fill marca-seleccion';
                icono.setAttribute('aria-hidden', 'true');
                enlace.querySelector('.numero-dia').append(icono);
                etiqueta += '. Seleccionado';
                // Refrescar también el indicador del día consultado, sin otra consulta mensual.
                enlace.classList.toggle('con-cosecha', conCosecha);
                enlace.querySelector('.indicador-cosecha')?.remove();
                etiqueta = etiqueta.replace(/\. Con cosecha/g, '');
                if (conCosecha) {
                    const punto = document.createElement('span');
                    punto.className = 'indicador-cosecha';
                    punto.setAttribute('aria-hidden', 'true');
                    enlace.append(punto);
                    etiqueta += '. Con cosecha';
                }
            }
            enlace.setAttribute('aria-label', etiqueta);
        });
    }

    async function navegar(valor, guardarHistoria = true) {
        const url = destino(valor);
        if (!url) return;
        if (controlador && ultimoDestino?.href === url.href) return;
        const actual = ++version;
        controlador?.abort();
        const peticion = new AbortController();
        controlador = peticion;
        ultimoDestino = url;
        const mesVisible = calendario.querySelector('[data-mes]').dataset.mes;
        const fecha = url.searchParams.get('fecha');
        const mes = url.searchParams.get('mes') || (fecha || raiz.dataset.hoy).slice(0, 7);
        const cambiarMes = mes !== mesVisible;
        const nombreMes = /^\d{4}-(0[1-9]|1[0-2])$/.test(mes)
            ? new Intl.DateTimeFormat('es-CL', {month: 'long', year: 'numeric'}).format(new Date(mes + '-01T12:00:00'))
            : 'el mes solicitado';
        texto.textContent = cambiarMes ? 'Cargando ' + nombreMes + '…' : 'Cargando ' + (fecha || raiz.dataset.hoy).split('-').reverse().join('/') + '…';
        carga.hidden = false;
        reintentar.hidden = true;
        estado.classList.remove('con-error');
        raiz.dataset.cargando = 'si';
        detalle.classList.add('historial-detalle-oculto');
        detalle.setAttribute('aria-hidden', 'true');
        detalle.setAttribute('inert', '');
        detalle.setAttribute('aria-busy', 'true');
        calendario.setAttribute('aria-busy', cambiarMes ? 'true' : 'false');
        grafico.setAttribute('aria-busy', 'true');
        raiz.querySelectorAll('.solicitado').forEach(e => e.classList.remove('solicitado'));
        raiz.querySelectorAll('a[data-fecha], a[data-grafico-fecha], a.mes-calendario').forEach(enlace => {
            if (destino(enlace.href)?.href === url.href) enlace.classList.add('solicitado');
        });
        if (guardarHistoria && location.href !== url.href) history.pushState(null, '', url);
        try {
            const respuesta = await fetch(url, {
                method: 'GET', credentials: 'same-origin', cache: 'no-store', signal: peticion.signal,
                headers: {'X-Historial-Parte': cambiarMes ? 'mes' : 'dia', 'X-Historial-Mes': mesVisible, 'X-Historial-Hoy': raiz.dataset.hoy}
            });
            if (actual !== version) return;
            const redireccion = new URL(respuesta.url);
            if (respuesta.redirected && redireccion.origin === location.origin && redireccion.pathname === '/accounts/login/') {
                location.assign(redireccion.href);
                return;
            }
            if (!respuesta.ok) throw new Error(respuesta.status === 403 ? 'permiso' : 'respuesta');
            const datos = await respuesta.json();
            if (actual !== version) return;
            const canonica = destino(datos.url);
            if (!canonica || typeof datos.detalle !== 'string' || typeof datos.grafico !== 'string' || typeof datos.fecha !== 'string'
                    || canonica.searchParams.get('fecha') !== datos.fecha || canonica.searchParams.get('mes') !== datos.mes
                    || datos.fecha.slice(0, 7) !== datos.mes
                    || (datos.mes !== mesVisible && typeof datos.calendario !== 'string')) throw new Error('respuesta');
            const fragmentos = {};
            const partes = [['grafico', '#graficoHistorial', 'data-fecha', datos.fecha],
                ['detalle', '#detalleHistorialDia', 'data-fecha', datos.fecha]];
            if (typeof datos.calendario === 'string') partes.push(['calendario', '#calendarioHistorial', 'data-mes', datos.mes]);
            for (const [nombre, selector, atributo, valor] of partes) {
                const plantilla = document.createElement('template');
                plantilla.innerHTML = datos[nombre];
                if (plantilla.content.querySelector(selector)?.getAttribute(atributo) !== valor) throw new Error('respuesta');
                fragmentos[nombre] = plantilla.content;
            }
            // El usuario puede haber movido el foco mientras esperaba la respuesta.
            const enfocado = document.activeElement;
            const focoBarra = grafico.contains(enfocado) ? enfocado.dataset.graficoFecha : null;
            const foco = fragmentos.calendario && calendario.contains(enfocado) ? enfocado.getAttribute('aria-label') : null;
            if (fragmentos.calendario) calendario.replaceChildren(fragmentos.calendario);
            grafico.replaceChildren(fragmentos.grafico);
            detalle.replaceChildren(fragmentos.detalle);
            raiz.dataset.hoy = datos.hoy;
            marcarFecha(datos.fecha, datos.con_cosecha === true);
            if (location.href !== canonica.href) history.replaceState(null, '', canonica);
            detalle.classList.remove('historial-detalle-oculto');
            detalle.removeAttribute('aria-hidden');
            detalle.removeAttribute('inert');
            texto.textContent = cambiarMes ? 'Mes actualizado.' : 'Día actualizado.';
            // Al reemplazar el mes, conservar el foco de teclado sin desplazar la página.
            if (focoBarra) {
                const conservar = Array.from(grafico.querySelectorAll('[data-grafico-fecha]'))
                    .find(e => e.dataset.graficoFecha === focoBarra) || grafico.querySelector('[aria-current="true"]');
                conservar?.focus({preventScroll: true});
            } else if (typeof datos.calendario === 'string' && foco) {
                const nuevoFoco = Array.from(calendario.querySelectorAll('a[aria-label]')).find(e => e.getAttribute('aria-label') === foco)
                    || document.getElementById('tituloCalendario');
                if (nuevoFoco.tagName !== 'A') nuevoFoco.setAttribute('tabindex', '-1');
                nuevoFoco.focus({preventScroll: true});
            }
        } catch (error) {
            if (actual !== version || error.name === 'AbortError') return;
            estado.classList.add('con-error');
            texto.textContent = error.message === 'permiso' ? 'Acceso no autorizado.' : 'No se pudo cargar.';
            reintentar.hidden = false;
            // El detalle anterior sigue oculto: nunca presentarlo como la nueva fecha.
        } finally {
            if (actual === version) {
                controlador = null;
                carga.hidden = true;
                detalle.setAttribute('aria-busy', 'false');
                calendario.setAttribute('aria-busy', 'false');
                grafico.setAttribute('aria-busy', 'false');
                raiz.querySelectorAll('.solicitado').forEach(e => e.classList.remove('solicitado'));
                raiz.dataset.cargando = 'no';
            }
        }
    }

    raiz.addEventListener('click', evento => {
        const enlace = evento.target.closest('a');
        if (!enlace || !(calendario.contains(enlace) || grafico.contains(enlace)) || evento.button > 0 || evento.ctrlKey || evento.metaKey || evento.shiftKey || evento.altKey) return;
        if (!destino(enlace.href)) return;
        evento.preventDefault();
        navegar(enlace.href);
    });
    function anticipar(enlace) {
        if (!enlace) return;
        document.getElementById('vistaFechaHistorial').textContent = enlace.dataset.vistaFecha;
        document.getElementById('vistaImporteHistorial').textContent = enlace.dataset.vistaImporte;
        document.getElementById('vistaEstadoHistorial').textContent = enlace.dataset.vistaEstado;
    }
    for (const evento of ['pointerover', 'focusin']) grafico.addEventListener(evento, e => {
        anticipar(e.target.closest('[data-grafico-fecha]'));
    });
    grafico.addEventListener('pointerleave', () => anticipar(
        grafico.contains(document.activeElement) && document.activeElement.matches('[data-grafico-fecha]')
            ? document.activeElement : grafico.querySelector('[aria-current="true"]')));
    grafico.addEventListener('focusout', e => {
        if (!grafico.contains(e.relatedTarget)) anticipar(grafico.querySelector('[aria-current="true"]'));
    });
    grafico.addEventListener('keydown', e => {
        if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) return;
        const enlaces = Array.from(grafico.querySelectorAll('[data-grafico-fecha]'));
        const indice = enlaces.indexOf(e.target);
        if (indice < 0) return;
        const siguiente = e.key === 'Home' ? 0 : e.key === 'End' ? enlaces.length - 1 : indice + (e.key === 'ArrowLeft' ? -1 : 1);
        if (enlaces[siguiente]) {
            e.preventDefault();
            enlaces[siguiente].focus({preventScroll: true});
        }
    });
    reintentar.addEventListener('click', () => navegar(ultimoDestino || location.href, false));
    window.addEventListener('popstate', () => navegar(location.href, false));
})();
