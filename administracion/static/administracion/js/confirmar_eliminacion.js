document.addEventListener('DOMContentLoaded', function () {
    const modalElemento = document.getElementById('modalConfirmarEliminacion');
    if (!modalElemento) return;

    const modal = bootstrap.Modal.getOrCreateInstance(modalElemento);
    const nombre = document.getElementById('nombreElementoEliminar');
    const confirmar = document.getElementById('confirmarEliminacion');
    let modalAnterior = null;
    let enviando = false;
    const etiquetaConfirmar = confirmar.innerHTML;
    const explicacion = modalElemento.querySelector('.modal-body p');
    const explicacionOriginal = explicacion.textContent;
    const avisoError = document.createElement('p');
    avisoError.className = 'alert alert-danger mt-3 mb-0';
    avisoError.setAttribute('role', 'alert'); avisoError.hidden = true;
    modalElemento.querySelector('.modal-body').append(avisoError);

    function notificar(mensaje, error = false) {
        let aviso = document.getElementById('avisoEliminacion');
        if (!aviso) {
            const contenedor = document.createElement('div');
            contenedor.className = 'toast-container position-fixed bottom-0 end-0 p-3';
            contenedor.style.zIndex = '1090';
            aviso = document.createElement('div'); aviso.id = 'avisoEliminacion';
            aviso.innerHTML = '<div class="d-flex"><div class="toast-body"></div><button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast" aria-label="Cerrar aviso"></button></div>';
            contenedor.append(aviso); document.body.append(contenedor);
        }
        aviso.className = 'toast border-0 text-bg-' + (error ? 'danger' : 'success');
        aviso.setAttribute('role', error ? 'alert' : 'status');
        aviso.setAttribute('aria-live', error ? 'assertive' : 'polite');
        aviso.querySelector('.toast-body').textContent = mensaje;
        bootstrap.Toast.getOrCreateInstance(aviso, {delay: error ? 8000 : 4000}).show();
    }

    async function eliminarHuerto(formulario) {
        // Solo huertos optan por AJAX. No reintentar automáticamente una escritura.
        enviando = true; confirmar.disabled = true; avisoError.hidden = true;
        confirmar.setAttribute('aria-busy', 'true');
        confirmar.innerHTML = '<span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>Eliminando…';
        const controlador = new AbortController();
        const reloj = setTimeout(() => controlador.abort(), 20000);
        let confirmado = false;
        try {
            const respuesta = await fetch(formulario.action, {method: 'POST', body: new FormData(formulario),
                credentials: 'same-origin', cache: 'no-store', signal: controlador.signal,
                headers: {'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'}});
            if (respuesta.redirected || respuesta.status === 403) throw new Error('No se pudo autorizar la operación. Actualiza la página y comprueba tu sesión.');
            const datos = respuesta.headers.get('content-type')?.includes('application/json') ? await respuesta.json() : null;
            if (!respuesta.ok) throw new Error(datos?.mensaje || 'No se pudo confirmar la eliminación. Actualiza la lista antes de reintentar.');
            if (datos?.ok !== true || datos.eliminado_id !== formulario.dataset.elementoId) throw new Error('No se pudo confirmar qué huerto se eliminó. Actualiza la lista antes de reintentar.');
            confirmado = true;
            const tarjeta = document.getElementById(formulario.dataset.tarjeta);
            const ventanas = Array.from(tarjeta?.querySelectorAll('[data-bs-target]') || [])
                .map(boton => document.querySelector(boton.dataset.bsTarget)).filter(Boolean);
            // No volver a abrir el formulario del elemento que acaba de eliminarse.
            modalAnterior = null; enviando = false;
            modalElemento.addEventListener('hidden.bs.modal', () => {
                tarjeta?.remove(); ventanas.forEach(ventana => ventana.remove());
                const lista = document.getElementById('listaHuertos');
                if (lista && !lista.querySelector('[data-huerto-tarjeta]')) {
                    const vacio = document.createElement('div'); vacio.className = 'col-12';
                    const texto = document.createElement('p'); texto.className = 'alert alert-warning text-center';
                    texto.textContent = 'Aún no tienes huertos registrados en el sistema.';
                    vacio.append(texto); lista.replaceChildren(vacio);
                }
                notificar(datos.mensaje || 'Huerto eliminado.');
                document.querySelector('[data-bs-target="#modalNuevoHuerto"]')?.focus({preventScroll: true});
            }, {once: true});
            modal.hide();
        } catch (error) {
            const mensaje = error.name === 'AbortError' ? 'El servidor está tardando. Actualiza la lista para comprobar el resultado antes de reintentar.' :
                error instanceof SyntaxError ? 'La respuesta del servidor no se pudo comprobar. Actualiza la lista antes de reintentar.' :
                error instanceof TypeError ? 'No se pudo confirmar la eliminación. Comprueba tu conexión y actualiza la lista antes de reintentar.' : error.message;
            avisoError.textContent = mensaje; avisoError.hidden = false;
            notificar('No se pudo confirmar la eliminación. Revisa el motivo en la ventana.', true);
        } finally {
            clearTimeout(reloj);
            if (!confirmado) {
                enviando = false; confirmar.disabled = false;
                confirmar.innerHTML = etiquetaConfirmar; confirmar.removeAttribute('aria-busy');
            }
        }
    }

    document.addEventListener('submit', function (evento) {
        const formulario = evento.target;
        if (!formulario.matches('form[data-confirmar-eliminacion]')) return;
        if (evento.submitter === confirmar && confirmar.form === formulario) {
            if (enviando) { evento.preventDefault(); return; }
            if (formulario.hasAttribute('data-eliminacion-ajax')) {
                evento.preventDefault(); eliminarHuerto(formulario); return;
            }
            enviando = true;
            confirmar.disabled = true;
            return;
        }
        evento.preventDefault();
        if (enviando) return;
        avisoError.hidden = true;
        explicacion.textContent = formulario.hasAttribute('data-eliminacion-ajax') ?
            'El servidor comprobará sus dependencias y protegerá el historial. Esta acción no se puede deshacer.' : explicacionOriginal;
        nombre.textContent = formulario.dataset.nombre;
        confirmar.setAttribute('form', formulario.id);
        confirmar.disabled = false;
        // Bootstrap muestra un modal a la vez: cerrar primero el de edición.
        modalAnterior = formulario.closest('.modal');
        if (modalAnterior) {
            modalAnterior.addEventListener('hidden.bs.modal', function () {
                modal.show();
            }, { once: true });
            bootstrap.Modal.getOrCreateInstance(modalAnterior).hide();
        } else {
            modal.show();
        }
    });

    modalElemento.addEventListener('hide.bs.modal', evento => { if (enviando) evento.preventDefault(); });
    modalElemento.addEventListener('hidden.bs.modal', function () {
        confirmar.removeAttribute('form');
        confirmar.disabled = true;
        nombre.textContent = '';
        confirmar.innerHTML = etiquetaConfirmar; confirmar.removeAttribute('aria-busy');
        avisoError.hidden = true;
        if (!enviando && modalAnterior) {
            bootstrap.Modal.getOrCreateInstance(modalAnterior).show();
        }
        modalAnterior = null;
    });
});
