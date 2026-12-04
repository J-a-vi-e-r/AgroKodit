// Solo identifica: cada entrega sigue necesitando confirmación y validación del servidor.
document.addEventListener('DOMContentLoaded', function () {
    const contenedor = document.getElementById('lectorQR');
    const video = document.getElementById('videoQR');
    const mensaje = document.getElementById('mensajeQR');
    const detener = document.getElementById('detenerQR');
    const iniciar = document.getElementById('iniciarQR');
    const cancelar = document.getElementById('cancelarLecturaQR');
    const lienzo = document.createElement('canvas');
    const contexto = lienzo.getContext('2d', {willReadFrequently: true});
    let flujo = null, solicitud = 0, ocupada = false, generacion = 0;
    let esperandoConfirmacion = false, ultimoQR = null;
    let reanudarDespues = false, enviando = false;
    function parar() {
        generacion++;
        if (flujo) flujo.getTracks().forEach(pista => pista.stop());
        flujo = null; video.srcObject = null; video.hidden = true;
        detener.hidden = true; iniciar.disabled = false;
        cancelAnimationFrame(solicitud);
        esperandoConfirmacion = false; ultimoQR = null;
        reanudarDespues = false; enviando = false;
        cancelar.hidden = true; cancelar.disabled = false;
        ocupada = false;
    }
    function pausarReconocida(desdeCamara) {
        reanudarDespues = desdeCamara;
        esperandoConfirmacion = true;
        cancelAnimationFrame(solicitud);
        video.pause();
        if (flujo) flujo.getTracks().forEach(pista => pista.stop());
        flujo = null; video.srcObject = null; video.hidden = true;
        detener.hidden = true; iniciar.disabled = true;
        cancelar.hidden = false;
    }
    async function identificar(texto) {
        if (ocupada || esperandoConfirmacion) return;
        const desdeCamara = Boolean(flujo);
        if (flujo) { esperandoConfirmacion = true; cancelAnimationFrame(solicitud); }
        else parar();
        ocupada = true;
        const intento = generacion;
        let identificada = false;
        const selector = document.getElementById('id_trabajador');
        selector.value = ''; selector.dispatchEvent(new Event('change'));
        try {
            const uuid = texto.trim();
            if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(uuid)) throw new Error('El QR no contiene un identificador válido.');
            // Liberar la cámara antes de consultar Django o el catálogo local.
            pausarReconocida(desdeCamara);
            mensaje.textContent = 'Identificando trabajador...';
            if (window.AgroJornada && window.AgroJornada.usarCatalogo()) {
                const datos = await window.AgroJornada.identificar(uuid);
                if (intento !== generacion) return;
                document.dispatchEvent(new CustomEvent('trabajador-identificado', {detail: datos}));
                identificada = true;
                mensaje.textContent = datos.nombre + ' identificado con la jornada descargada. Confirma la entrega.';
                return;
            }
            const respuesta = await fetch(contenedor.dataset.url + '?identificador=' + encodeURIComponent(uuid), {credentials: 'same-origin', cache: 'no-store', headers: {'Accept': 'application/json'}});
            if (respuesta.redirected) throw new Error('La sesión terminó. Vuelve a iniciar sesión.');
            if (!(respuesta.headers.get('content-type') || '').includes('application/json')) throw new Error('No se pudo identificar. Comprueba tu sesión y conexión.');
            const datos = await respuesta.json();
            if (!respuesta.ok) throw new Error(datos.error || 'No tienes permiso para identificar trabajadores.');
            if (intento !== generacion) return;
            document.dispatchEvent(new CustomEvent('trabajador-identificado', {detail: datos}));
            identificada = true;
            mensaje.textContent = datos.nombre + ' identificado. Revisa la cantidad y confirma la entrega.';
        } catch (error) {
            if (intento !== generacion) return;
            mensaje.textContent = error instanceof TypeError ? 'Sin conexión. Prepara la jornada antes de usar el QR offline.' : error.message;
        }
        finally {
            // Una consulta cancelada no puede cambiar una lectura posterior.
            if (intento === generacion) {
                ocupada = false;
                if (!identificada) {
                    esperandoConfirmacion = false;
                    if (flujo) solicitud = requestAnimationFrame(cuadro);
                    else {
                        reanudarDespues = false; ultimoQR = null;
                        iniciar.disabled = false; cancelar.hidden = true;
                    }
                }
            }
        }
    }
    function leer(imagen, ancho, alto) {
        const escala = Math.min(1, 1280 / Math.max(ancho, alto));
        lienzo.width = Math.max(1, Math.round(ancho * escala));
        lienzo.height = Math.max(1, Math.round(alto * escala));
        contexto.drawImage(imagen, 0, 0, lienzo.width, lienzo.height);
        const pixeles = contexto.getImageData(0, 0, lienzo.width, lienzo.height);
        return jsQR(pixeles.data, pixeles.width, pixeles.height);
    }
    function cuadro() {
        if (!flujo || esperandoConfirmacion || ocupada) return;
        try {
            if (video.readyState >= 2) {
                const codigo = leer(video, video.videoWidth, video.videoHeight);
                // El QR debe salir del encuadre antes de volver a identificar el mismo.
                if (codigo && codigo.data !== ultimoQR) { ultimoQR = codigo.data; identificar(codigo.data); return; }
                if (!codigo) ultimoQR = null;
            }
            solicitud = requestAnimationFrame(cuadro);
        } catch (error) { parar(); mensaje.textContent = 'No se pudo leer la cámara. Vuelve a escanear o usa Buscar trabajador.'; }
    }
    async function abrirCamara() {
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { mensaje.textContent = 'La cámara no está disponible. Usa Buscar trabajador.'; return; }
        iniciar.disabled = true;
        const intento = ++generacion;
        try {
            const nuevo = await navigator.mediaDevices.getUserMedia({video: {facingMode: 'environment'}, audio: false});
            if (intento !== generacion) { nuevo.getTracks().forEach(pista => pista.stop()); return; }
            flujo = nuevo; video.srcObject = flujo; video.hidden = false; detener.hidden = false;
            await video.play(); mensaje.textContent = 'Apunta al QR del trabajador.'; cuadro();
        } catch (error) { parar(); mensaje.textContent = 'No se pudo abrir la cámara. Revisa el permiso o usa Buscar trabajador.'; }
    }
    iniciar.addEventListener('click', abrirCamara);
    detener.addEventListener('click', parar);
    function continuarEscaneo() {
        const reabrir = reanudarDespues && !document.hidden;
        esperandoConfirmacion = false;
        reanudarDespues = false; enviando = false;
        cancelar.hidden = true; cancelar.disabled = false; iniciar.disabled = false;
        mensaje.textContent = 'Listo para identificar al siguiente trabajador.';
        if (reabrir) abrirCamara();
    }
    document.addEventListener('cosecha-lista-siguiente', continuarEscaneo);
    document.addEventListener('cosecha-rechazada', function () {
        enviando = false; cancelar.disabled = false;
        mensaje.textContent = 'Revisa el aviso. Puedes reintentar esta entrega o cancelar la lectura.';
    });
    document.addEventListener('cosecha-registrando', function () {
        enviando = true; cancelar.disabled = true;
    });
    cancelar.addEventListener('click', function () {
        if (enviando) return;
        generacion++; ocupada = false;
        // Solo limpiar la lectura sin confirmar; nunca borrar pendientes de IndexedDB.
        const selector = document.getElementById('id_trabajador');
        selector.value = ''; selector.dispatchEvent(new Event('change'));
        document.getElementById('buscarTrabajadorTexto').value = '';
        document.getElementById('errorRegistroCosecha').hidden = true;
        esperandoConfirmacion = false; reanudarDespues = false; cancelar.hidden = true;
        iniciar.disabled = false;
        abrirCamara();
    });
    document.addEventListener('trabajador-buscado', function (evento) {
        parar();
        document.dispatchEvent(new CustomEvent('trabajador-identificado', {detail: evento.detail}));
        pausarReconocida(false);
        mensaje.textContent = 'Trabajador seleccionado. Confirma la entrega.';
    });
    window.addEventListener('pagehide', parar);
    document.addEventListener('visibilitychange', function () { if (document.hidden) parar(); });
});
