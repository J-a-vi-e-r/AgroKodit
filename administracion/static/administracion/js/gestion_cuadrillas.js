function iniciarGestionCuadrillas() {
    const modal = document.getElementById('modalEditarCuadrilla');
    if (!modal) return;
    const cuerpo = modal.querySelector('.modal-body');
    if (modal.dataset.inicializado) return;
    modal.dataset.inicializado = 'true';
    let ventana;
    const errorPagina = document.getElementById('errorCuadrillas');
    function abrirVentana() {
        // Un fallo al cargar Bootstrap no debe cancelar los manejadores ni navegar.
        if (!window.bootstrap || !window.bootstrap.Modal) {
            errorPagina.textContent = 'No se pudo cargar la ventana de edición. Recarga la página con conexión a internet.';
            errorPagina.hidden = false;
            return false;
        }
        errorPagina.hidden = true;
        ventana = window.bootstrap.Modal.getOrCreateInstance(modal);
        ventana.show();
        return true;
    }
    let guardando = false, carga = 0, botonOrigen = null, cargandoUrl = null, controlador = null;

    function prepararFormulario(formulario) {
        const cuartel = formulario.querySelector('[name="cuartel"]');
        const modalidad = formulario.querySelector('[name="modalidad_pago"]');
        const unidades = JSON.parse(formulario.querySelector('script[type="application/json"]').textContent);
        formulario.querySelectorAll('[data-ayuda-campo]').forEach(ayuda => {
            const campo = formulario.elements.namedItem(ayuda.dataset.ayudaCampo);
            if (!campo) return;
            const referencias = new Set((campo.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean));
            referencias.add(ayuda.id);
            campo.setAttribute('aria-describedby', [...referencias].join(' '));
        });
        const buscar = formulario.querySelector('.buscar-integrante');
        const solo = formulario.querySelector('.solo-equipo input');
        const lista = formulario.querySelector('.lista-candidatos');
        const [totalMarcados, totalDisponibles, coincidencias] = formulario.querySelector('.conteo-equipo').querySelectorAll('strong');
        const mensaje = formulario.querySelector('.sinCandidatosCuadrilla');
        const marcar = formulario.querySelector('.marcar-visibles');
        const limpiar = formulario.querySelector('.limpiar-equipo');
        const normalizar = texto => texto.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '').trim();
        const ordenar = new Intl.Collator('es', {sensitivity: 'base'});
        const filas = Array.from(formulario.querySelectorAll('.candidatoCuadrilla'), fila => {
            const casilla = fila.querySelector('input');
            const nombre = fila.querySelector('strong').textContent;
            return {fila, casilla, nombre, clave: normalizar(nombre), rut: casilla.value.toLowerCase().replace(/[.-]/g, '')};
        });
        filas.sort((a, b) => ordenar.compare(a.nombre, b.nombre) || a.rut.localeCompare(b.rut));
        for (const {fila} of filas) lista.append(fila);

        function filtrar() {
            const texto = normalizar(buscar.value);
            const rut = texto.replace(/[.\s-]/g, '');
            let disponibles = 0, seleccionados = 0, visibles = 0, porMarcar = 0;
            for (const {fila, casilla, clave, rut: id} of filas) {
                // La búsqueda oculta filas, pero solo el cuartel determina qué casillas se envían.
                const coincide = clave.includes(texto) || (rut && id.includes(rut));
                const visible = !casilla.disabled && coincide && (!solo.checked || casilla.checked);
                if (!visible && document.activeElement === casilla) solo.focus();
                fila.hidden = !visible;
                if (casilla.disabled) continue;
                disponibles++;
                if (casilla.checked) seleccionados++;
                if (visible) visibles++;
                if (visible && !casilla.checked) porMarcar++;
            }
            totalMarcados.textContent = seleccionados;
            totalDisponibles.textContent = disponibles;
            coincidencias.textContent = visibles;
            coincidencias.parentElement.hidden = !texto && !solo.checked;
            // No perder el foco del modal al deshabilitar la acción recién usada.
            if ((!porMarcar && document.activeElement === marcar)
                || (!seleccionados && document.activeElement === limpiar)) solo.focus();
            marcar.disabled = !porMarcar;
            limpiar.disabled = !seleccionados;
            mensaje.hidden = visibles > 0;
            if (!visibles) {
                mensaje.textContent = !cuartel.value ? 'Selecciona un cuartel.'
                    : !disponibles ? 'No hay trabajadores disponibles para este cuartel.'
                    : solo.checked && !seleccionados ? 'No hay trabajadores seleccionados.'
                    : 'No hay coincidencias con estos filtros.';
            }
        }
        let anterior = cuartel.value;
        function aplicarCuartel() {
            if (anterior !== cuartel.value && filas.some(({casilla}) => casilla.checked)
                && !window.confirm('Cambiar de cuartel quitará toda la selección actual. ¿Continuar?')) {
                cuartel.value = anterior;
                return;
            }
            anterior = cuartel.value;
            for (const {fila, casilla} of filas) {
                casilla.disabled = !anterior || fila.dataset.cuartel !== anterior;
                if (casilla.disabled) casilla.checked = false;
            }
            buscar.value = '';
            solo.checked = false;
            filtrar();
            validarModalidad();
        }
        buscar.addEventListener('input', filtrar);
        buscar.addEventListener('keydown', evento => {
            if (evento.key === 'Enter') evento.preventDefault();
        });
        solo.addEventListener('change', filtrar);
        lista.addEventListener('change', filtrar);
        marcar.addEventListener('click', () => {
            for (const {fila, casilla} of filas) {
                if (!fila.hidden && !casilla.disabled) casilla.checked = true;
            }
            filtrar();
        });
        limpiar.addEventListener('click', () => {
            for (const {casilla} of filas) casilla.checked = false;
            solo.checked = false;
            filtrar();
        });
        function validarModalidad() {
            formulario.querySelectorAll('[data-ayuda-pago]').forEach(ayuda => {
                ayuda.hidden = ayuda.dataset.ayudaPago !== modalidad.value;
            });
            const incompatible = Boolean(cuartel.value && modalidad.value === 'COLECTIVO_BIN' && unidades[cuartel.value] !== 'BIN');
            const aviso = formulario.querySelector('.avisoModalidad');
            aviso.hidden = !incompatible;
            modalidad.setCustomValidity(incompatible ? aviso.textContent : '');
        }
        cuartel.addEventListener('change', aplicarCuartel);
        modalidad.addEventListener('change', validarModalidad);
        aplicarCuartel();
    }
    document.querySelectorAll('.gestionCuadrilla').forEach(prepararFormulario);

    document.addEventListener('click', async function (evento) {
        const enlace = evento.target.closest('.editar-cuadrilla');
        if (!enlace) return;
        evento.preventDefault();
        if (guardando) return;
        // Un doble clic comparte la consulta en curso; no reutilizar formularios obsoletos.
        if (cargandoUrl === enlace.dataset.editarUrl) return;
        if (!abrirVentana()) return;
        botonOrigen = enlace;
        const turno = ++carga;
        controlador?.abort();
        controlador = new AbortController();
        cargandoUrl = enlace.dataset.editarUrl;
        cuerpo.setAttribute('aria-busy', 'true');
        cuerpo.innerHTML = '<div class="d-flex align-items-center gap-2 py-3 text-muted" role="status"><span class="spinner-border spinner-border-sm" aria-hidden="true"></span><span>Cargando cuadrilla…</span></div>';
        try {
            const respuesta = await fetch(enlace.dataset.editarUrl, {headers: {'X-Requested-With': 'XMLHttpRequest'}, credentials: 'same-origin', cache: 'no-store', signal: controlador.signal});
            if (respuesta.redirected || !respuesta.ok) throw new Error('No se pudo abrir la cuadrilla. Comprueba tu sesión y vuelve a intentarlo.');
            const contenido = await respuesta.text();
            if (turno !== carga) return;
            cuerpo.innerHTML = contenido;
            const formulario = cuerpo.querySelector('#formEditarCuadrilla');
            if (!formulario) throw new Error('Vuelve a iniciar sesión para editar la cuadrilla.');
            prepararFormulario(formulario);
        } catch (error) {
            if (turno !== carga || error.name === 'AbortError') return;
            cuerpo.innerHTML = '<p class="alert alert-danger" role="alert"></p>';
            cuerpo.firstElementChild.textContent = error.message;
        } finally {
            if (turno === carga) {
                cargandoUrl = null;
                cuerpo.setAttribute('aria-busy', 'false');
            }
        }
    });

    modal.addEventListener('submit', async function (evento) {
        const formulario = evento.target;
        if (formulario.id !== 'formEditarCuadrilla') return;
        evento.preventDefault();
        if (guardando || !formulario.reportValidity()) return;
        guardando = true;
        const boton = formulario.querySelector('[type="submit"]');
        boton.disabled = true; boton.textContent = 'Guardando…';
        const aviso = formulario.querySelector('.errorGuardarCuadrilla');
        aviso.hidden = true;
        try {
            // FormData conserva el token CSRF. El servidor vuelve a validar roles y pagos.
            const respuesta = await fetch(formulario.action, {method: 'POST', body: new FormData(formulario),
                headers: {'X-Requested-With': 'XMLHttpRequest'}, credentials: 'same-origin'});
            if (respuesta.redirected || respuesta.status === 403) throw new Error('Actualiza la página o inicia sesión de nuevo para guardar.');
            if (respuesta.status === 400) {
                cuerpo.innerHTML = await respuesta.text();
                prepararFormulario(cuerpo.querySelector('#formEditarCuadrilla'));
                cuerpo.querySelector('[role="alert"]:not([hidden])')?.scrollIntoView({block: 'nearest'});
                return;
            }
            if (!respuesta.ok) throw new Error('No se pudo confirmar el cambio. Revisa la cuadrilla antes de reintentar.');
            const datos = await respuesta.json();
            const tarjeta = document.getElementById('cuadrilla-' + datos.id);
            if (!datos.ok || !tarjeta || !datos.tarjeta) throw new Error('Recarga la página para comprobar el resultado antes de reintentar.');
            const fragmento = document.createElement('template'); fragmento.innerHTML = datos.tarjeta;
            tarjeta.replaceWith(fragmento.content.firstElementChild);
            const mensaje = document.getElementById('mensajeCuadrillas');
            mensaje.textContent = datos.mensaje; mensaje.hidden = false;
            guardando = false;
            ventana.hide();
        } catch (error) {
            aviso.textContent = error.message; aviso.hidden = false;
        } finally {
            guardando = false;
            boton.disabled = false; boton.textContent = 'Guardar cambios';
        }
    });
    // No cerrar mientras llega la confirmación, ni aplicar una carga antigua a otro modal.
    modal.addEventListener('hide.bs.modal', evento => {
        if (guardando) evento.preventDefault();
        else { carga++; controlador?.abort(); cargandoUrl = null; cuerpo.setAttribute('aria-busy', 'false'); }
    });
    modal.addEventListener('hidden.bs.modal', () => {
        if (botonOrigen) {
            const tarjeta = document.getElementById(botonOrigen.closest('.card')?.id);
            (tarjeta?.querySelector('.editar-cuadrilla') || botonOrigen).focus();
        }
    });
    const crear = document.getElementById('modalCrearCuadrilla');
    if (modal.dataset.abrir) abrirVentana();
    else if (crear?.dataset?.abrir && window.bootstrap?.Modal) {
        window.bootstrap.Modal.getOrCreateInstance(crear).show();
    }
}
// Funciona también si el archivo se carga después de DOMContentLoaded.
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', iniciarGestionCuadrillas);
else iniciarGestionCuadrillas();
