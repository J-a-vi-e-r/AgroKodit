/* El fragmento no se envía al servidor ni se guarda en almacenamiento local. */
(() => {
    'use strict';
    document.documentElement.classList.add('registro-pasos-iniciando');
    let codigo = new URLSearchParams(window.location.hash.slice(1)).get('codigo') || '';
    if (window.location.hash) history.replaceState(null, '', window.location.pathname);
    document.addEventListener('DOMContentLoaded', () => {
        const campo = document.getElementById('id_codigo');
        const formulario = document.getElementById('registroInvitacion');
        const previa = document.getElementById('comprobarInvitacion');
        const clave = formulario?.elements.password1, repetir = formulario?.elements.password2;
        if (clave && repetir) {
            const aviso = document.createElement('p');
            aviso.className = 'text-danger small mt-1';
            aviso.id = 'errorRepeticion';
            aviso.setAttribute('role', 'alert');
            (repetir.closest('.input-group') || repetir).after(aviso);
            repetir.setAttribute('aria-describedby', [repetir.getAttribute('aria-describedby'), aviso.id].filter(Boolean).join(' '));
            function comparar(escritura = false) {
                const parcial = escritura && clave.value.startsWith(repetir.value);
                const distinto = !parcial && repetir.value && clave.value !== repetir.value;
                aviso.textContent = distinto ? 'Las contraseñas no coinciden.' : '';
                repetir.setCustomValidity(aviso.textContent);
                repetir.setAttribute('aria-invalid', distinto ? 'true' : 'false');
                return !distinto;
            }
            for (const entrada of [clave, repetir]) entrada.addEventListener('input', () => comparar(true));
            repetir.addEventListener('blur', () => comparar());
            formulario.addEventListener('submit', evento => {
                if (!comparar()) { evento.preventDefault(); repetir.focus(); }
            });
        }
        if (campo && /^[A-Za-z0-9_-]{43}$/.test(codigo)) campo.value = codigo;
        codigo = '';
        const panel = document.getElementById('entradaCodigoInvitacion');
        const mostrar = document.getElementById('mostrarCodigoInvitacion');
        let errorServidor = panel?.dataset.estado === 'error';
        let editado = false;
        let invalidar = () => {}, salir = () => {}, reabrir = () => {};
        function actualizar() {
            if (!campo || !panel) return;
            const cantidad = campo.value.length;
            const comprobando = previa?.getAttribute('aria-busy') === 'true';
            const ocupado = formulario?.getAttribute('aria-busy') === 'true' || comprobando;
            const error = errorServidor && !editado;
            panel.dataset.estado = ocupado ? 'enviando' : error ? 'error' : cantidad ? 'introducido' : 'vacio';
            campo.setAttribute('aria-invalid', error && panel.dataset.errorCampo === 'si' ? 'true' : 'false');
            document.getElementById('contadorCodigoInvitacion').textContent = `${cantidad} / 43`;
            document.getElementById('estadoCodigoInvitacion').textContent = comprobando ? 'Comprobando invitación…' : ocupado ? 'Enviando registro…' : error ? 'Revisa el aviso del formulario' : cantidad ? 'Código introducido' : 'Sin comprobar';
            for (const grupo of panel.querySelectorAll('[data-hasta]')) grupo.dataset.introducido = cantidad >= Number(grupo.dataset.hasta) ? 'si' : 'no';
        }
        // Solo presentación: no recortar, agrupar, cambiar mayúsculas ni validar el secreto.
        campo?.addEventListener('input', () => { editado = true; invalidar(); actualizar(); });
        mostrar?.addEventListener('click', () => {
            const visible = campo.type === 'password';
            campo.type = visible ? 'text' : 'password';
            mostrar.setAttribute('aria-pressed', String(visible));
            mostrar.setAttribute('aria-label', visible ? 'Ocultar código de invitación' : 'Mostrar código de invitación');
            mostrar.title = visible ? 'Ocultar código' : 'Mostrar código';
            mostrar.querySelector('i').className = visible ? 'bi bi-eye-slash' : 'bi bi-eye';
        });
        if (panel && formulario) {
            // El bloqueo y spinner siguen siendo los únicos de AgroEnvios.
            new MutationObserver(actualizar).observe(formulario, {attributes: true, attributeFilter: ['aria-busy']});
            if (previa) new MutationObserver(actualizar).observe(previa, {attributes: true, attributeFilter: ['aria-busy']});
            actualizar();
        }
        const limpiar = () => {
            invalidar(); salir();
            if (campo) campo.value = '';
            if (clave) clave.value = '';
            if (repetir) { repetir.value = ''; repetir.setCustomValidity(''); }
            if (campo) campo.type = 'password';
            mostrar?.setAttribute('aria-pressed', 'false');
            mostrar?.setAttribute('aria-label', 'Mostrar código de invitación');
            if (mostrar) { mostrar.title = 'Mostrar código'; mostrar.querySelector('i').className = 'bi bi-eye'; }
            actualizar();
        };
        window.addEventListener('pagehide', limpiar);
        window.addEventListener('pageshow', evento => {
            if (evento.persisted) { limpiar(); reabrir(); }
        });

        const modal = document.getElementById('modalTuInvitacion');
        const rut = document.getElementById('id_rut');
        const grupoRut = rut?.closest('[data-campo-registro]');
        const contenedor = document.getElementById('camposPrimeraEtapa');
        const confirmada = document.getElementById('invitacionComprobada');
        const volver = document.getElementById('cancelarInvitacion');
        const error = document.getElementById('errorComprobacionInvitacion');
        const marcaCodigo = document.createComment('posición del código');
        const marcaRut = document.createComment('posición del RUT');
        let comprobada = null, version = 0, controlador = null, enviando = false;
        let motivoCierre = 'pendiente', cancelando = false;
        function informarError(texto) {
            error.textContent = texto; error.hidden = false;
            errorServidor = true; editado = false; actualizar();
        }
        try {
            if (!formulario || !panel || !previa || !grupoRut || !modal?.showModal || !window.AgroEnvios) return;
            panel.before(marcaCodigo); grupoRut.before(marcaRut);
            document.documentElement.classList.add('registro-dos-pasos');
            invalidar = () => {
                comprobada = null; version++; controlador?.abort();
                confirmada.hidden = true; error.hidden = true;
            };
            const abrir = () => {
                invalidar(); motivoCierre = 'pendiente'; cancelando = false; formulario.hidden = true;
                panel.hidden = false; rut.readOnly = false;
                contenedor.append(panel, grupoRut);
                if (!modal.open) modal.showModal();
                campo.focus();
            };
            salir = () => {
                if (!document.documentElement.classList.contains('registro-dos-pasos')) return;
                motivoCierre = 'navegacion'; formulario.hidden = true; confirmada.hidden = true;
                if (modal.open) modal.close('navegacion');
            };
            const cancelar = () => {
                if (cancelando) return;
                cancelando = true; motivoCierre = 'cancelacion'; invalidar(); formulario.hidden = true;
                // Mantener el diálogo hasta navegar: no enseñar un paso intermedio.
                window.location.replace(volver.href);
            };
            reabrir = abrir;
            rut.setAttribute('aria-describedby', 'ayudaRutInvitacion');
            rut.addEventListener('input', () => { editado = true; invalidar(); actualizar(); });
            volver.addEventListener('click', evento => { evento.preventDefault(); cancelar(); });
            modal.addEventListener('cancel', evento => { evento.preventDefault(); cancelar(); });
            modal.addEventListener('close', () => {
                if (!document.documentElement.classList.contains('registro-dos-pasos')) return;
                // Un evento antiguo no debe cancelar un diálogo reabierto al volver.
                if (modal.open) return;
                if (!['exito', 'navegacion'].includes(motivoCierre)) cancelar();
            });
            document.getElementById('cambiarInvitacion').addEventListener('click', abrir);
            formulario.addEventListener('submit', evento => {
                if (!document.documentElement.classList.contains('registro-dos-pasos')) return;
                if (!comprobada || campo.value !== comprobada.codigo || rut.value !== comprobada.rut) {
                    evento.preventDefault(); abrir();
                }
            });
            previa.addEventListener('submit', async evento => {
                evento.preventDefault();
                if (cancelando || enviando || !previa.reportValidity()) return;
                const boton = document.getElementById('continuarInvitacion');
                if (!window.AgroEnvios.iniciar(previa, boton, 'Comprobando…', true)) return;
                enviando = true; error.hidden = true;
                const intento = ++version;
                const pareja = {codigo: campo.value, rut: rut.value};
                controlador = new AbortController();
                const reloj = setTimeout(() => controlador?.abort(), 12000);
                try {
                    const respuesta = await fetch(previa.action, {method: 'POST', body: new FormData(previa),
                        credentials: 'same-origin', cache: 'no-store', redirect: 'error', signal: controlador.signal,
                        headers: {'Accept': 'application/json'}});
                    if (!(respuesta.headers.get('Content-Type') || '').includes('application/json')) {
                        if (!cancelando && intento === version && modal.open) informarError(respuesta.status === 403
                            ? 'No pudimos verificar el acceso. Recarga esta página y vuelve a intentarlo.'
                            : 'No pudimos comprobar la invitación. Intenta nuevamente más tarde.');
                        return;
                    }
                    const dato = await respuesta.json();
                    if (cancelando || intento !== version || !modal.open || campo.value !== pareja.codigo || rut.value !== pareja.rut) return;
                    if (!respuesta.ok || dato.valida !== true) {
                        informarError(dato.error || 'No pudimos comprobar la invitación. Intenta nuevamente.'); return;
                    }
                    comprobada = pareja;
                    marcaCodigo.after(panel); marcaRut.after(grupoRut);
                    panel.hidden = true; rut.readOnly = true;
                    motivoCierre = 'exito'; modal.close('exito'); confirmada.hidden = false; formulario.hidden = false;
                    document.getElementById('introduccionRegistro').textContent = 'Paso 2 de 2 · Completa tus datos personales.';
                    formulario.querySelector('[name="nombre"]')?.focus();
                } catch (fallo) {
                    if (!cancelando && intento === version && modal.open) informarError('No pudimos comprobar la invitación. Revisa la conexión y vuelve a intentar.');
                } finally {
                    clearTimeout(reloj); controlador = null; enviando = false;
                    window.AgroEnvios.finalizar(previa); actualizar();
                }
            });
            abrir();
        } catch (fallo) {
            // Si el navegador no admite el diálogo, conservar el formulario original.
            reabrir = () => {};
            document.documentElement.classList.remove('registro-dos-pasos');
            if (marcaCodigo.isConnected) marcaCodigo.after(panel);
            if (marcaRut.isConnected) marcaRut.after(grupoRut);
            if (modal?.open) modal.close();
            if (panel) panel.hidden = false;
            if (rut) rut.readOnly = false;
            if (formulario) formulario.hidden = false;
        } finally {
            document.documentElement.classList.remove('registro-pasos-iniciando');
        }
    });
})();
