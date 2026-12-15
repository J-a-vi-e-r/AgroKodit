// El servidor confirma la operación; no anticipar éxito ni repetir el envío.
(() => {
    const formulario = document.getElementById('formAsignarPendiente');
    if (!formulario) return;
    let enviando = false;
    formulario.addEventListener('submit', evento => {
        if (enviando) { evento.preventDefault(); return; }
        if (!formulario.checkValidity()) return;
        enviando = true;
        formulario.setAttribute('aria-busy', 'true');
        document.getElementById('confirmarAsignacion').disabled = true;
        document.getElementById('cargaAsignacion').hidden = false;
        document.getElementById('textoAsignacion').textContent = 'Asignando…';
        document.getElementById('estadoAsignacion').textContent = 'Esperando confirmación.';
    });
    window.addEventListener('pageshow', evento => {
        // Volver con Atrás permite revisar el formulario, sin reenviarlo solo.
        if (!evento.persisted) return;
        enviando = false;
        formulario.setAttribute('aria-busy', 'false');
        document.getElementById('confirmarAsignacion').disabled = false;
        document.getElementById('cargaAsignacion').hidden = true;
        document.getElementById('textoAsignacion').textContent = 'Confirmar asignación';
        document.getElementById('estadoAsignacion').textContent = '';
    });
})();
