// Flujo preparado: solo se carga cuando los reportes se activan explícitamente.
document.addEventListener('DOMContentLoaded', () => {
    const formulario = document.getElementById('formFinalizarJornada');
    if (!formulario) return;
    const modal = document.getElementById('modalFinalizarJornada');
    const boton = document.getElementById('confirmarFinalizarJornada');
    const validacion = document.getElementById('validacionCierre');
    formulario.addEventListener('invalid', evento => {
        evento.target.setAttribute('aria-invalid', 'true');
        validacion.textContent = 'Marca las dos casillas después de revisar la producción y los pendientes.';
    }, true);
    formulario.addEventListener('change', evento => {
        evento.target.removeAttribute('aria-invalid');
        if (formulario.matches(':valid')) validacion.textContent = '';
    });
    const aviso = document.getElementById('avisoFinalizarJornada');
    let generacion = 0, enviando = false, revisando = false, esperandoCola = false;
    async function respuestaJSON(respuesta) {
        if (respuesta.redirected || !(respuesta.headers.get('content-type') || '').includes('application/json')) {
            throw new Error('No se pudo comprobar la sesión. Revisa tus reportes antes de reintentar el cierre.');
        }
        const datos = await respuesta.json();
        if (!respuesta.ok) throw new Error(datos.error || 'No se pudo confirmar el cierre. Conserva la información y revisa tus reportes.');
        return datos;
    }
    modal.addEventListener('hidden.bs.modal', () => {
        generacion++;
        if (!enviando) {
            formulario.reset();
            validacion.textContent = '';
            formulario.querySelectorAll('[aria-invalid]').forEach(campo => campo.removeAttribute('aria-invalid'));
        }
    });
    async function revisar() {
        if (revisando || enviando) return;
        const intento = ++generacion;
        revisando = true; esperandoCola = false;
        boton.disabled = true; aviso.textContent = 'Comprobando pendientes de este dispositivo…';
        try {
            const cola = await window.AgroJornada.pendientesParaCierre();
            if (cola.pendientes) { esperandoCola = true; throw new Error('Sincroniza o revisa tus pendientes antes de finalizar. Se conservan en este dispositivo.'); }
            if (cola.procesando) { esperandoCola = true; throw new Error('Espera a que termine el registro o la sincronización.'); }
            if (!navigator.onLine) throw new Error('Conéctate para revisar y finalizar la jornada.');
            const datos = await respuestaJSON(await fetch(formulario.dataset.revisionUrl, {credentials: 'same-origin', cache: 'no-store'}));
            if (intento !== generacion) return;
            formulario.elements.revision.value = datos.token;
            formulario.elements.pendientes_dispositivo.value = '0';
            document.getElementById('resumenFinalizarJornada').textContent =
                `${datos.cuadrilla} · ${datos.fecha.split('-').reverse().join('/')} · ${datos.entregas} entrega${datos.entregas === 1 ? '' : 's'} · ${datos.trabajadores} persona${datos.trabajadores === 1 ? '' : 's'} · ${datos.bines} bin${datos.bines === 1 ? '' : 'es'}`;
            aviso.textContent = datos.puede_cerrar ? datos.aviso : 'El cierre actual requiere al menos un bin y, para pago colectivo, aportes registrados.';
            boton.disabled = !datos.puede_cerrar;
        } catch (error) { if (intento === generacion) aviso.textContent = error.message || 'No se pudo revisar la jornada. Reintenta cuando tengas conexión.'; }
        finally { revisando = false; }
    }
    modal.addEventListener('show.bs.modal', revisar);
    document.addEventListener('jornada-pendientes', evento => {
        if (esperandoCola && !evento.detail.pendientes && modal.classList.contains('show')) revisar();
    });
    formulario.addEventListener('submit', async evento => {
        evento.preventDefault();
        if (enviando || boton.disabled) return;
        enviando = true; boton.disabled = true;
        modal.querySelectorAll('[data-bs-dismiss]').forEach(b => { b.disabled = true; });
        aviso.textContent = 'Confirmando cierre…';
        try {
            const resultado = await window.AgroJornada.finalizarDesdeDispositivo(async csrf => {
                const cuerpo = new FormData(formulario); cuerpo.set('pendientes_dispositivo', '0'); cuerpo.set('csrfmiddlewaretoken', csrf);
                return respuestaJSON(await fetch(formulario.action, {method: 'POST', credentials: 'same-origin', cache: 'no-store',
                    headers: {'X-CSRFToken': csrf}, body: cuerpo}));
            });
            if (resultado.cerrada !== true) throw new Error('No se recibió confirmación. Revisa tus reportes antes de reintentar.');
            location.assign(resultado.reportes_url + (resultado.aviso ? '?pdf=pendiente' : '?cierre=confirmado'));
        } catch (error) { aviso.textContent = error instanceof TypeError ? 'No se recibió confirmación del cierre. Revisa tus reportes; reintentar no duplica la jornada.' : error.message; boton.disabled = false; }
        finally { enviando = false; modal.querySelectorAll('[data-bs-dismiss]').forEach(b => { b.disabled = false; }); }
    });
});
