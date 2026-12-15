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
    const selector = document.getElementById('id_trabajador');
    const campo = document.getElementById('buscarTrabajadorTexto');
    const cantidad = document.getElementById('id_cantidad');
    const formulario = document.getElementById('formRegistroCosecha');
    let flujo, cuadroId, limiteCamara, limiteFicha, generacion = 0;
    let enviando = false, seleccion = null, actividad;
    const cantidades = new Map();

    function parar() {
        clearTimeout(limiteCamara);
        cancelAnimationFrame(cuadroId);
        flujo?.getTracks().forEach(pista => pista.stop());
        flujo = null;
        video.srcObject = null;
        lienzo.width = 0;
        video.hidden = detener.hidden = true;
        iniciar.disabled = enviando;
    }
    function descartar(aviso = '', guardarCantidad = true) {
        if (enviando) return;
        generacion++;
        parar();
        clearTimeout(limiteFicha);
        if (seleccion && !guardarCantidad) cantidades.delete(seleccion.qr_uuid);
        if (seleccion && !cantidad.readOnly && guardarCantidad) cantidades.set(seleccion.qr_uuid, cantidad.value);
        seleccion = null;
        cancelar.hidden = true;
        if (selector.value) {
            selector.value = '';
            selector.dispatchEvent(new Event('change'));
        }
        document.getElementById('id_trabajador_qr').value = '';
        document.getElementById('botonRegistrarCosecha').disabled = true;
        document.getElementById('errorRegistroCosecha').hidden = true;
        mensaje.textContent = aviso;
    }
    function revisarFicha() {
        if (!seleccion || enviando) return;
        const falta = actividad + 60000 - Date.now();
        if (falta > 0) limiteFicha = setTimeout(revisarFicha, falta);
        else if ((cantidad.readOnly || !cantidad.value && !cantidad.validity.badInput) &&
                 !window.AgroJornada.hayBorrador(seleccion.qr_uuid)) {
            descartar('Selección retirada por inactividad.');
        }
    }
    function renovar() {
        if (!seleccion) return;
        actividad = Date.now();
        clearTimeout(limiteFicha);
        limiteFicha = setTimeout(revisarFicha, 60000);
    }
    for (const tipo of ['pointerdown', 'keydown', 'input']) formulario.addEventListener(tipo, renovar);
    function mostrar(datos, camara) {
        seleccion = datos;
        cancelar.textContent = camara ? 'Cancelar selección' : 'Cambiar trabajador';
        cancelar.hidden = false;
        mensaje.textContent = camara ? 'Lectura QR correcta.' : 'Selección manual.';
        if (datos.tipo_unidad !== 'CAPACHO') cantidad.value = cantidades.get(datos.qr_uuid) || '';
        document.dispatchEvent(new CustomEvent('trabajador-identificado', {detail: datos}));
        renovar();
    }
    async function consultar(uuid) {
        if (window.AgroJornada.usarCatalogo()) return window.AgroJornada.identificar(uuid);
        const respuesta = await fetch(contenedor.dataset.url + '?identificador=' + encodeURIComponent(uuid),
            {credentials: 'same-origin', cache: 'no-store', headers: {'Accept': 'application/json'}});
        if (respuesta.redirected) throw new Error('La sesión terminó. Vuelve a iniciar sesión.');
        const datos = await respuesta.json();
        if (!respuesta.ok) throw new Error(respuesta.status === 404 ? window.AgroJornada.sinAsignacion : datos.error);
        return datos;
    }
    async function identificar(texto) {
        parar();
        const intento = generacion;
        try {
            const uuid = texto.trim();
            if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(uuid)) throw new Error('El QR no contiene un identificador válido.');
            mensaje.textContent = 'Identificando…';
            const datos = await consultar(uuid);
            if (intento === generacion && !document.hidden) mostrar(datos, true);
        } catch (error) {
            if (intento === generacion) descartar(error instanceof TypeError ? 'Comprueba tu conexión y vuelve a identificar.' : error.message);
        }
    }
    window.AgroJornada.validarFicha = async qr => {
        const actual = seleccion;
        if (!actual || actual.qr_uuid !== qr || selector.value !== actual.trabajador ||
            document.getElementById('id_trabajador_qr').value !== qr || campo.value) return false;
        try {
            const nueva = await consultar(qr);
            if (actual !== seleccion || campo.value || selector.value !== actual.trabajador) return false;
            if (['qr_uuid','trabajador','cuadrilla_id','cuartel_id','tipo_unidad','aporte','cuartel','huerto','predio']
                .every(k => nueva[k] === actual[k])) return nueva;
            descartar('La asignación cambió. Vuelve a identificar.');
        } catch (error) {
            if (actual === seleccion) descartar(error instanceof TypeError ? 'Revisa la conexión y vuelve a identificar.' : error.message);
        }
        return false;
    };
    function leer(imagen, ancho, alto) {
        const escala = Math.min(1, 1280 / Math.max(ancho, alto));
        lienzo.width = Math.max(1, Math.round(ancho * escala));
        lienzo.height = Math.max(1, Math.round(alto * escala));
        contexto.drawImage(imagen, 0, 0, lienzo.width, lienzo.height);
        const pixeles = contexto.getImageData(0, 0, lienzo.width, lienzo.height);
        return jsQR(pixeles.data, pixeles.width, pixeles.height);
    }
    function cuadro() {
        if (!flujo) return;
        try {
            if (video.readyState >= 2) {
                const codigo = leer(video, video.videoWidth, video.videoHeight);
                if (codigo) return identificar(codigo.data);
            }
            cuadroId = requestAnimationFrame(cuadro);
        } catch { descartar('No se pudo leer la cámara. Vuelve a escanear o usa la búsqueda.'); }
    }
    async function abrirCamara() {
        if (document.hidden || enviando || iniciar.disabled) return;
        descartar();
        document.dispatchEvent(new Event('limpiar-busqueda'));
        const intento = generacion;
        iniciar.disabled = true;
        detener.hidden = false;
        try {
            const nuevo = await navigator.mediaDevices.getUserMedia({video: {facingMode: 'environment'}, audio: false});
            if (intento !== generacion) { nuevo.getTracks().forEach(pista => pista.stop()); return; }
            flujo = video.srcObject = nuevo;
            video.hidden = false;
            await video.play();
            if (intento !== generacion) return;
            limiteCamara = setTimeout(() => descartar('Escaneo finalizado por inactividad.'), 30000);
            mensaje.textContent = 'Apunta al QR del trabajador.';
            cuadro();
        } catch {
            if (intento === generacion) descartar('No se pudo abrir la cámara. Revisa el permiso o usa la búsqueda.');
        }
    }
    function bloquear(valor) {
        enviando = campo.disabled = cancelar.disabled = iniciar.disabled = valor;
        document.getElementById('buscarTrabajadorBoton').disabled = valor;
    }
    iniciar.addEventListener('click', abrirCamara);
    detener.addEventListener('click', () => descartar());
    cancelar.addEventListener('click', () => { descartar('', false); campo.focus(); });
    document.addEventListener('descartar-seleccion', () => descartar());
    document.addEventListener('trabajador-buscado', evento => { if (!enviando) mostrar(evento.detail, false); });
    document.addEventListener('cosecha-registrando', () => bloquear(true));
    document.addEventListener('cosecha-rechazada', () => { bloquear(false); renovar(); });
    document.addEventListener('cosecha-lista-siguiente', () => {
        bloquear(false);
        if (seleccion) cantidades.delete(seleccion.qr_uuid);
        descartar('', false);
    });
    selector.addEventListener('change', () => {
        if (!selector.value && !enviando && seleccion) descartar();
    });
    function salir() {
        generacion++;
        parar();
        if (!seleccion) mensaje.textContent = '';
    }
    document.getElementById('entregas-tab')?.addEventListener('hide.bs.tab', salir);
    document.addEventListener('agro-bloqueo', salir);
    window.addEventListener('pagehide', salir);
    document.addEventListener('visibilitychange', () => {
        if (document.hidden) salir();
        else { clearTimeout(limiteFicha); revisarFicha(); }
    });
});
