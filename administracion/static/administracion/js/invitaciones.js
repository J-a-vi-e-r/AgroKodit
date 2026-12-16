/* El código solo vive en esta respuesta; no se guarda en el navegador. */
(() => {
    'use strict';
    // El documento sigue siendo un GET. El secreto solo viaja en la respuesta del POST.
    let version = 0;
    document.addEventListener('submit', async evento => {
        const form = evento.target;
        if (form.id !== 'formInvitacion' || evento.defaultPrevented || !window.AgroEnvios) return;
        evento.preventDefault();
        if (!AgroEnvios.iniciar(form, evento.submitter, 'Generando…', true)) return;
        const turno = ++version;
        const control = new AbortController();
        const reloj = setTimeout(() => control.abort(), 20000);
        try {
            const respuesta = await fetch(form.action, {method:'POST', body:new FormData(form),
                cache:'no-store', redirect:'error', signal:control.signal});
            const html = await respuesta.text();
            if (turno !== version || !form.isConnected || (window.PlazoAgro && !PlazoAgro.vigente())) return;
            const pagina = new DOMParser().parseFromString(html, 'text/html');
            const nuevo = pagina.getElementById('gestionInvitaciones');
            if (!nuevo || !(respuesta.ok ? nuevo.querySelector('#codigoInvitacion') :
                respuesta.status === 400 && nuevo.querySelector('#formInvitacion'))) throw Error();
            AgroEnvios.finalizar(form);
            document.getElementById('gestionInvitaciones').replaceWith(nuevo);
            prepararCopia();
            nuevo.querySelector('#codigoInvitacion, #rutInvitacion')?.focus();
        } catch {
            if (turno === version) AgroEnvios.incierto(form);
        } finally {
            clearTimeout(reloj);
        }
    }, true);

    function prepararCopia() {
        const campo = document.getElementById('codigoInvitacion');
        const copiar = document.getElementById('copiarCodigoInvitacion');
        const enlace = document.getElementById('copiarEnlaceInvitacion');
        const estado = document.getElementById('estadoCopiaInvitacion');
        async function copiarTexto(texto, esEnlace) {
            if (!campo?.value) return;
            try {
                if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(texto);
                else {
                    const original = campo.value;
                    campo.value = texto;
                    campo.focus(); campo.select(); campo.setSelectionRange(0, campo.value.length);
                    try {
                        if (!document.execCommand('copy')) throw new Error('Copia no disponible');
                    } finally { campo.value = original; }
                }
                estado.className = 'small text-success mt-2 mb-0';
                estado.textContent = esEnlace ? 'Enlace copiado. Entrégalo solo a la persona invitada.' : 'Código copiado.';
            } catch (_) {
                campo.focus(); campo.select();
                estado.className = 'small text-danger mt-2 mb-0';
                estado.textContent = 'No pudimos copiarlo. Mantén pulsado el código para copiarlo manualmente.';
            }
        }
        copiar?.addEventListener('click', () => copiarTexto(campo.value, false));
        enlace?.addEventListener('click', () => {
            const destino = new URL(enlace.dataset.registro, location.origin);
            destino.hash = new URLSearchParams({codigo: campo.value}).toString();
            copiarTexto(destino.href, true);
        });
    }
    prepararCopia();
    window.addEventListener('pagehide', () => {
        version++;
        const campo = document.getElementById('codigoInvitacion');
        if (campo) campo.value = campo.defaultValue = '';
    });
    window.addEventListener('pageshow', evento => {
        if (evento.persisted) location.replace(location.href);
    });
})();
