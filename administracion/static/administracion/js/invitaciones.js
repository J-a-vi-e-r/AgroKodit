/* El código solo vive en esta respuesta; no se guarda en el navegador. */
(() => {
    'use strict';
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
    const retirarCodigo = () => {
        if (!campo) return;
        campo.value = ''; campo.textContent = '';
        copiar.disabled = true;
        if (enlace) enlace.disabled = true;
        estado.textContent = 'Por seguridad, el código ya no se muestra. Vuelve al listado.';
    };
    window.addEventListener('pagehide', retirarCodigo);
    window.addEventListener('pageshow', evento => {
        if (evento.persisted) retirarCodigo();
    });
})();
