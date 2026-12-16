// Se registra solo el cierre explícito. Ningún GET ni renderizado marca lectura.
(() => {
    const formulario = document.querySelector('#formAvisoUso, #formContacto');
    if (!formulario || !window.fetch || !window.AbortController) return;
    let enviando = false;
    formulario.addEventListener('submit', async evento => {
        evento.preventDefault();
        if (enviando) return;
        enviando = true;
        const boton = formulario.querySelector('button');
        const aviso = formulario.closest('.aviso-uso');
        const error = aviso.querySelector('[role="status"]');
        error.hidden = true; boton.disabled = true; formulario.setAttribute('aria-busy', 'true');
        const controlador = new AbortController();
        const limite = setTimeout(() => controlador.abort(), 10000);
        try {
            const respuesta = await fetch(formulario.action, {method: 'POST', body: new FormData(formulario),
                credentials: 'same-origin', headers: {'X-Requested-With': 'XMLHttpRequest'}, signal: controlador.signal});
            if (formulario.id === 'formAvisoUso' && respuesta.status === 400) {
                error.textContent = 'El aviso cambió. Abre Mi perfil para consultar la versión actual.';
                error.hidden = false;
                return;
            }
            if (!respuesta.ok || respuesta.redirected || (await respuesta.json()).cerrado !== true) throw new Error('Sin confirmación');
            aviso.remove();
        } catch (_) {
            error.textContent = 'No pudimos confirmar el cierre. Puedes reintentar; tu perfil sigue disponible.';
            error.hidden = false;
        } finally {
            clearTimeout(limite); enviando = false; boton.disabled = false; formulario.removeAttribute('aria-busy');
        }
    });
})();
