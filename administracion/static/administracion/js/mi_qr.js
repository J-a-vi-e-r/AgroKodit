// Solo conserva el UUID propio durante un plazo limitado; nunca una sesión o contraseña.
document.addEventListener('DOMContentLoaded', async () => {
    if (document.querySelector('[data-publica="si"]') && !window.PlazoAgro?.vigente()) return;
    if (window.PlazoAgro && !PlazoAgro.vigente()) return;
    if (window.__agroMiQRIniciada) return;
    window.__agroMiQRIniciada = true;
    const clave = 'agrokodit-mi-qr-v1';
    let cancelada = false, solicitud = null;
    const borrar = () => { try { localStorage.removeItem(clave); } catch (error) {} };
    const leer = () => {
        try {
            const dato = JSON.parse(localStorage.getItem(clave));
            if (dato && dato.marca === window.PlazoAgro?.marca && /^[0-9a-f-]{36}$/i.test(dato.qr) && Date.parse(dato.hasta) > Date.now()) return dato;
        } catch (error) {}
        borrar(); return null;
    };
    if (document.getElementById('formLogin')) { borrar(); return; }
    for (const form of document.querySelectorAll('form[action]')) {
        if (new URL(form.action).pathname.endsWith('/logout/')) form.addEventListener('submit', () => {
            cancelada = true; solicitud?.abort(); borrar();
        });
    }
    const anterior = leer();
    if (document.body.dataset.cuentaActiva === 'si' && anterior && anterior.qr !== document.body.dataset.qrPropio) borrar();
    const formularioLocal = document.getElementById('jornadaOffline');
    if (formularioLocal && formularioLocal.dataset.publica === 'si' && leer()) {
        location.replace(new URL('mi-qr/', document.querySelector('link[rel="manifest"]').href).href); return;
    }
    const tarjeta = document.getElementById('miQR'); if (!tarjeta) return;
    const estado = document.getElementById('estadoMiQR');
    let verificadoHasta = null, qrDibujado = null;
    const identidadAutorizada = document.body.dataset.cuentaActiva === 'si' && /^[0-9a-f-]{36}$/i.test(document.body.dataset.qrPropio || '');
    function mostrar(dato) {
        if (cancelada || (qrDibujado === dato.qr && document.querySelector('#miCodigoQR svg'))) return;
        if (typeof window.qrcode !== 'function') throw new Error('No se pudo cargar tu QR. Vuelve a abrirlo con conexión.');
        const codigo = qrcode(0, 'M'); codigo.addData(dato.qr, 'Byte'); codigo.make();
        document.getElementById('miCodigoQR').innerHTML = codigo.createSvgTag({cellSize: 8, margin: 32, scalable: true});
        const svg = document.querySelector('#miCodigoQR svg'); svg.style.width = '100%'; svg.style.height = 'auto';
        qrDibujado = dato.qr;
    }
    async function prepararPantalla() {
        if (!navigator.serviceWorker || !window.isSecureContext) throw new Error('El QR se muestra online; preparar offline requiere HTTPS.');
        const registro = await Promise.race([navigator.serviceWorker.ready, new Promise((_, reject) => setTimeout(() => reject(new Error('Recarga con internet para preparar tu QR offline.')), 12000))]);
        if (registro.waiting) throw new Error('Actualiza AgroKODIT y abre nuevamente tu QR para prepararlo offline.');
        await new Promise((resolve, reject) => {
            const canal = new MessageChannel();
            const reloj = setTimeout(() => { canal.port1.close(); reject(new Error('No se pudo preparar el QR offline; actualiza AgroKODIT y vuelve a abrirlo.')); }, 20000);
            canal.port1.onmessage = evento => { clearTimeout(reloj); canal.port1.close(); evento.data.ok ? resolve() : reject(new Error('El QR se muestra, pero no se completó su preparación offline.')); };
            registro.active.postMessage({type: 'PREPARAR_QR_PROPIO'}, [canal.port2]);
        });
    }
    function local() {
        const dato = leer();
        if (!dato) throw new Error('Abre tu QR con sesión válida e internet para prepararlo en este dispositivo.');
        mostrar(dato); estado.textContent = 'QR propio disponible localmente.';
    }
    // La página privada ya autenticó al dueño. Dibujar su UUID no concede permisos.
    // La consulta posterior sigue comprobando el rol y el plazo para conservarlo offline.
    try {
        if (identidadAutorizada) {
            mostrar({qr: document.body.dataset.qrPropio});
            estado.textContent = 'Tu QR permanente. Preparando uso sin conexión…';
        }
        if (!navigator.onLine) local();
        else {
            solicitud = new AbortController();
            const reloj = setTimeout(() => solicitud.abort(), 12000);
            let dato;
            try {
                const respuesta = await fetch(tarjeta.dataset.url, {credentials: 'same-origin', cache: 'no-store', redirect: 'error', signal: solicitud.signal, headers: {'Accept': 'application/json'}});
                if ([401, 403].includes(respuesta.status)) {
                    cancelada = true; borrar(); document.getElementById('miCodigoQR').replaceChildren();
                    if (respuesta.status === 401) window.AgroSesion?.iniciarSesion();
                    throw new Error('Inicia sesión como Temporero/a para abrir tu QR.');
                }
                if (!respuesta.ok) throw new Error('No se pudo comprobar la disponibilidad del QR sin conexión.');
                dato = await respuesta.json();
                if (!/^[0-9a-f-]{36}$/i.test(dato.qr || '') || !(Date.parse(dato.hasta) > Date.now()) ||
                    (identidadAutorizada && dato.qr !== document.body.dataset.qrPropio)) {
                    cancelada = true; borrar(); document.getElementById('miCodigoQR').replaceChildren();
                    throw new Error('No se pudo verificar tu QR. Vuelve a iniciar sesión.');
                }
            } finally { clearTimeout(reloj); }
            if (cancelada) return;
            mostrar(dato); verificadoHasta = dato.hasta;
            estado.textContent = 'QR propio verificado. Preparando disponibilidad local…';
            await prepararPantalla();
            if (cancelada) return;
            localStorage.setItem(clave, JSON.stringify({marca: window.PlazoAgro?.marca, qr: dato.qr, hasta: dato.hasta}));
            local();
        }
    } catch (error) {
        if (!cancelada && (error instanceof TypeError || error.name === 'AbortError') && leer()) local();
        else estado.textContent = error.name === 'AbortError' ? 'No se pudo preparar el QR sin conexión. Reintenta con internet.' : error.message;
    }
    setInterval(() => {
        if (!leer() && (verificadoHasta ? Date.parse(verificadoHasta) <= Date.now() : !identidadAutorizada)) {
            document.getElementById('miCodigoQR').replaceChildren();
            estado.textContent = 'El QR local caducó. Abre esta pantalla con sesión válida e internet.';
        }
    }, 30000);
    window.addEventListener('storage', evento => {
        if (evento.key === clave && !evento.newValue) {
            cancelada = true; solicitud?.abort();
            verificadoHasta = null;
            document.getElementById('miCodigoQR').replaceChildren();
            estado.textContent = 'QR local retirado. Abre esta pantalla con sesión válida e internet.';
        }
    });
});
