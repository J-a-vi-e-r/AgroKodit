(() => {
    if (!('serviceWorker' in navigator) || !window.isSecureContext) return;
    const ruta = document.currentScript.dataset.serviceWorker;
    let solicitada = false;
    navigator.serviceWorker.addEventListener('controllerchange', () => {
        if (solicitada) window.location.reload();
        else document.getElementById('actualizacionAgroKODIT')?.remove();
    });
    navigator.serviceWorker.addEventListener('message', evento => {
        if (evento.data?.type !== 'ACTUALIZACION_AGROKODIT_FALLIDA') return;
        solicitada = false;
        const aviso = document.getElementById('actualizacionAgroKODIT');
        if (aviso) {
            aviso.querySelector('p').textContent = 'No se pudo descargar la actualización. El modo anterior y tus pendientes se conservan. Reintenta con conexión.';
            aviso.querySelector('button').disabled = false;
        }
    });
    window.addEventListener('load', async () => {
        try {
            const registro = await navigator.serviceWorker.register(ruta, {updateViaCache: 'none'});
            function avisar() {
                if (!registro.waiting || document.getElementById('actualizacionAgroKODIT')) return;
                const aviso = document.createElement('div');
                aviso.id = 'actualizacionAgroKODIT'; aviso.className = 'alert alert-success m-3';
                aviso.setAttribute('role', 'status');
                const texto = document.createElement('p');
                texto.textContent = 'Hay una actualización de AgroKODIT. Guarda cualquier formulario antes de actualizar.';
                const boton = document.createElement('button');
                boton.type = 'button'; boton.className = 'btn btn-success'; boton.textContent = 'Actualizar AgroKODIT';
                boton.addEventListener('click', () => {
                    if (!registro.waiting) return;
                    solicitada = true; boton.disabled = true;
                    registro.waiting.postMessage({type: 'ACTUALIZAR_AGROKODIT'});
                });
                aviso.append(texto, boton); document.body.prepend(aviso);
            }
            avisar();
            registro.addEventListener('updatefound', () => {
                const nuevo = registro.installing;
                if (nuevo) nuevo.addEventListener('statechange', () => {
                    if (nuevo.state === 'installed' && navigator.serviceWorker.controller) avisar();
                });
            });
            await registro.update();
        } catch (error) {
            // La web online sigue funcionando aunque el navegador no permita instalar.
            console.warn('No se pudo registrar la PWA de AgroKODIT.');
        }
    });
})();
