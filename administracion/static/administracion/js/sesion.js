/* Una pantalla restaurada no demuestra que la sesión siga siendo válida. */
(() => {
    'use strict';
    const script = document.currentScript;
    const urls = {...script.dataset};
    if (window.AgroSesion?.version === 'sesion-7') return;
    let pendiente = null, consultaActual = null, aviso, ultimaCuenta, navegando = false;
    let ultimaValidacion = -Infinity, siguienteIntento = 0, fallos = 0, ultimoError = '';
    const VIGENCIA_LECTURA = 30000, registros = [];
    const privada = () => document.body.dataset.cuentaActiva === 'si';
    const publica = () => Boolean(document.querySelector('[data-publica="si"]'));
    const offline = () => document.getElementById('jornadaOffline') ? urls.entregas :
        document.getElementById('miQR') ? urls.qr : null;
    const bloqueada = () => document.documentElement.classList.contains('sesion-verificando');
    const tipoNavegacion = () => window.performance?.getEntriesByType?.('navigation')[0]?.type || 'navigate';
    // Solo una señal de invalidación, nunca identidad ni autorización.
    const CLAVE_REVISION = 'agrokodit-sesion-revision-v1';
    const LOGIN_PENDIENTE = 'agrokodit-sesion-login-v1';
    const leerRevision = () => { try { return localStorage.getItem(CLAVE_REVISION); } catch (error) { return null; } };
    let revision = leerRevision(), revisionPendiente = false, canal;
    try { if (typeof BroadcastChannel !== 'undefined') canal = new BroadcastChannel(CLAVE_REVISION); } catch (error) {}
    function recibirRevision(nueva) {
        if (window.PlazoAgro && !PlazoAgro.vigente()) return;
        if (typeof nueva !== 'string' || nueva === revision) return;
        revision = nueva; revisionPendiente = true; ultimaValidacion = -Infinity; siguienteIntento = 0;
        if (privada() || publica()) ocultar();
        // No aceptar una respuesta iniciada antes de cambiar la sesión.
        suspender();
        comprobar({forzar: true, motivo: 'otra_pestana'});
    }
    function revisarRevision() {
        const nueva = leerRevision();
        if (nueva && nueva !== revision) recibirRevision(nueva);
    }
    if (canal) canal.onmessage = evento => recibirRevision(evento.data);
    window.addEventListener('storage', evento => { if (evento.key === CLAVE_REVISION) recibirRevision(evento.newValue); });
    document.addEventListener('submit', evento => {
        if (evento.target.id === 'formLogin' && !evento.defaultPrevented) {
            try { sessionStorage.setItem(LOGIN_PENDIENTE, '1'); } catch (error) {}
        }
    });
    function registrar(motivo, resultado, inicio, http = null, servidor = null) {
        registros.push({motivo, resultado, http, ms: Math.max(0, Date.now() - inicio), servidor_ms: servidor});
        if (registros.length > 20) registros.shift();
    }
    function ocultar() { document.documentElement.classList.add('sesion-verificando'); }
    function retirarAviso() { aviso?.remove(); aviso = null; }
    document.addEventListener('agro-bloqueo', () => { navegando = true; suspender(); });
    function mostrar() {
        const revisada = bloqueada();
        revisionPendiente = false;
        document.documentElement.classList.remove('sesion-verificando'); retirarAviso();
        if (revisada) document.dispatchEvent(new CustomEvent('agrokodit-sesion-confirmada'));
    }
    function informar(texto, fallo = false) {
        if (!aviso) {
            aviso = document.createElement('div'); aviso.className = 'sesion-aviso';
            aviso.setAttribute('role', 'status'); aviso.setAttribute('aria-live', 'polite');
            const icono = document.createElement('span'); icono.className = 'sesion-indicador';
            icono.setAttribute('aria-hidden', 'true');
            const parrafo = document.createElement('p');
            const boton = document.createElement('button'); boton.type = 'button';
            boton.textContent = 'Verificar sesión'; boton.addEventListener('click', () => comprobar({forzar: true, motivo: 'manual'}));
            aviso.append(icono, parrafo, boton); document.body.append(aviso);
        }
        if (aviso.querySelector('p').textContent !== texto) aviso.querySelector('p').textContent = texto;
        aviso.querySelector('button').hidden = !fallo;
        aviso.querySelector('.sesion-indicador').hidden = fallo;
        aviso.setAttribute('aria-busy', String(!fallo));
        aviso.classList.toggle('sesion-aviso-error', fallo);
    }
    function indicarConsulta(manual = false) {
        if (bloqueada() || manual) informar('Comprobando sesión…');
    }
    // Una respuesta de entregas acredita conectividad, nunca sustituye validar la sesión.
    document.addEventListener('agro-servidor-disponible', () => {
        if (consultaActual) consultaActual.huboRespuesta = true;
    });
    function login() {
        if (navegando || (window.PlazoAgro && !PlazoAgro.vigente())) return;
        if (location.pathname === new URL(urls.login, location.origin).pathname) { mostrar(); return; }
        navegando = true;
        retirarAviso();
        ocultar();
        // Planillera conserva sus UUID y borradores antes de navegar.
        const evento = new CustomEvent('agrokodit-sesion-caducada', {cancelable: true});
        if (!document.dispatchEvent(evento)) return;
        const destino = new URL(urls.login, location.origin);
        destino.searchParams.set('next', location.pathname + location.search);
        location.replace(destino.href);
    }
    function conservarYSalirOffline(ruta) {
        if (navegando || (window.PlazoAgro && !PlazoAgro.vigente())) return;
        navegando = true;
        retirarAviso();
        ocultar();
        const destino = new URL(ruta, location.origin).href;
        if (document.dispatchEvent(new CustomEvent('agrokodit-sesion-offline', {cancelable: true, detail: {destino}}))) location.replace(destino);
    }
    window.AgroSesion = {version: 'sesion-7', iniciarSesion: login,
        // Solo códigos y tiempos de esta página: sin cuenta, URL, tokens ni contenido.
        diagnostico: () => ({version: 'sesion-7', navegacion: tipoNavegacion(),
            online: navigator.onLine, oculta: document.hidden, enCurso: Boolean(pendiente),
            eventos: registros.map(r => ({...r}))}), errorConservacion: () => {
        navegando = false;
        informar('No pudimos conservar el borrador. Reintenta sin cerrar esta pantalla. Tus pendientes se conservan.', true);
    }};
    async function comprobar({restaurada = false, forzar = false, motivo = 'regreso'} = {}) {
        if (navegando || (window.PlazoAgro && !PlazoAgro.vigente())) return;
        if (!privada() && !publica() && !document.getElementById('formLogin')) return;
        // La restauración puede llegar mientras ya hay una lectura en curso:
        // ocultar entonces, sin lanzar una segunda solicitud.
        if (restaurada && privada()) ocultar();
        if (pendiente) {
            if (bloqueada()) indicarConsulta();
            // Un retorno inmediato puede coincidir con el abort de la pestaña oculta.
            // Esperar a su finalización; nunca dejar dos lecturas simultáneas.
            if (consultaActual?.cancelada) return pendiente.then(() => {
                if (!document.hidden) return comprobar({restaurada, forzar, motivo});
            });
            return pendiente;
        }
        if (!navigator.onLine) {
            if (revisionPendiente) { informar('Conéctate para comprobar tu sesión. Tus pendientes se conservan.', true); return; }
            if (!privada()) return;
            ocultar();
            const ruta = offline();
            if (ruta) conservarYSalirOffline(ruta);
            else informar('Conéctate para comprobar tu sesión.', true);
            return;
        }
        // Es un calendario de sondeos, no autorización ni ampliación de sesión.
        // Cada operación sigue validándose en Django. Una restauración y el
        // reintento manual no aceptan una lectura anterior como validación.
        if (!forzar && !bloqueada() && Date.now() < siguienteIntento) {
            if (ultimoError) informar(ultimoError, true);
            return;
        }
        if (!forzar && !restaurada && !bloqueada() && Date.now() - ultimaValidacion < VIGENCIA_LECTURA) return;
        if (document.hidden) return;
        if (forzar || bloqueada()) retirarAviso();
        indicarConsulta(forzar);
        const consulta = {controlador: new AbortController(), cancelada: false, timeout: false};
        consultaActual = consulta;
        pendiente = (async () => {
            const inicio = Date.now();
            let http = null, servidor = null;
            const reloj = setTimeout(() => { consulta.timeout = true; consulta.controlador.abort(); }, 8000);
            const fallo = codigo => Object.assign(new Error('Comprobación no disponible'), {codigo});
            try {
                const respuesta = await fetch(urls.estado, {credentials: 'same-origin', cache: 'no-store',
                    redirect: 'manual', signal: consulta.controlador.signal, headers: {'Accept': 'application/json'}});
                if (consulta.cancelada) return;
                http = respuesta.status;
                const duracion = respuesta.headers?.get('Server-Timing')?.match(/(?:^|,)\s*app;dur=([\d.]+)/);
                servidor = duracion ? Number(duracion[1]) : null;
                if (respuesta.type === 'opaqueredirect' || (http >= 300 && http < 400)) throw fallo('REDIRECCION');
                if (respuesta.status === 401) {
                    registrar(motivo, 'SESION_INVALIDA', inicio, http, servidor);
                    if (privada() || publica()) window.PlazoAgro ? PlazoAgro.bloquear('Tu sesión ya no está activa') : login();
                    else mostrar();
                    return;
                }
                if (!respuesta.ok) throw fallo('HTTP_' + respuesta.status);
                if (!respuesta.headers?.get('Content-Type')?.toLowerCase().includes('application/json')) throw fallo('RESPUESTA_NO_JSON');
                const dato = await respuesta.json();
                if (consulta.cancelada) return;
                if (dato.autenticado !== true || typeof dato.cuenta !== 'string' || typeof dato.destino !== 'string') throw fallo('RESPUESTA_INVALIDA');
                const destino = new URL(dato.destino, location.origin);
                if (destino.origin !== location.origin || destino.pathname === new URL(urls.login, location.origin).pathname) throw fallo('DESTINO_INVALIDO');
                const cuenta = document.body.dataset.enviosCuenta;
                if (!privada() || cuenta !== dato.cuenta || (ultimaCuenta && ultimaCuenta !== dato.cuenta)) {
                    registrar(motivo, 'CAMBIO_DE_PANTALLA_O_CUENTA', inicio, http, servidor);
                    navegando = true; ocultar(); retirarAviso();
                    // La misma conservación que al caducar, también al cambiar de cuenta.
                    const evento = new CustomEvent('agrokodit-sesion-caducada', {cancelable: true, detail: {destino: destino.href}});
                    if (document.dispatchEvent(evento)) location.replace(destino.href);
                    return;
                }
                ultimaValidacion = Date.now(); fallos = 0; siguienteIntento = 0; ultimoError = '';
                document.dispatchEvent(new Event('agro-servidor-disponible'));
                registrar(motivo, 'CORRECTO', inicio, http, servidor);
                ultimaCuenta = dato.cuenta; mostrar();
            } catch (error) {
                if (consulta.cancelada) return;
                const codigo = consulta.timeout ? 'TIEMPO_AGOTADO' : error.codigo || (error instanceof SyntaxError ? 'JSON_INVALIDO' : 'RED_NO_DISPONIBLE');
                registrar(motivo, codigo, inicio, http, servidor);
                fallos++;
                siguienteIntento = Date.now() + Math.min(60000, 15000 * fallos);
                // La carcasa pública aplica sus propias autorizaciones offline por cuenta.
                if (privada()) {
                    const ruta = offline();
                    if (ruta && !navigator.onLine) conservarYSalirOffline(ruta);
                    else {
                        const temporal = ['TIEMPO_AGOTADO', 'RED_NO_DISPONIBLE'].includes(codigo);
                        if (temporal && !forzar && !bloqueada() && !revisionPendiente) {
                            if (!consulta.huboRespuesta) document.dispatchEvent(new Event('agro-conexion-incierta'));
                            // El primer fallo transitorio no requiere intervención.
                            if (fallos === 1) return;
                        }
                        ultimoError = codigo === 'TIEMPO_AGOTADO' ? 'No se pudo verificar tu sesión a tiempo. Revisa la conexión.' :
                        codigo.startsWith('HTTP_') ? 'El servidor no pudo comprobar la sesión. Reintenta en un momento.' :
                        ['RESPUESTA_NO_JSON', 'RESPUESTA_INVALIDA', 'JSON_INVALIDO', 'REDIRECCION', 'DESTINO_INVALIDO'].includes(codigo) ?
                        'El servidor devolvió una respuesta inesperada. Reintenta y revisa la conexión si continúa.' :
                        'No pudimos comprobar tu sesión. Revisa la conexión y reintenta.';
                        informar(ultimoError, true);
                    }
                } else if (publica() && revisionPendiente) informar('No pudimos comprobar tu sesión. Reintenta con conexión; tus pendientes se conservan.', true);
                else if (publica()) mostrar();
                else mostrar();
            } finally {
                if (consulta.cancelada) registrar(motivo, 'SUSPENDIDA_AL_OCULTAR', inicio, http, servidor);
                clearTimeout(reloj); pendiente = null; consultaActual = null;
            }
        })();
        return pendiente;
    }
    function suspender() {
        if (!consultaActual) return;
        consultaActual.cancelada = true; consultaActual.controlador.abort();
        retirarAviso();
    }
    document.addEventListener('DOMContentLoaded', () => {
        // Notificar el login/logout confirmado por la página de destino,
        // sin repetir la señal por cada navegación privada ordinaria.
        let desdeLogin = false;
        try {
            desdeLogin = sessionStorage.getItem(LOGIN_PENDIENTE) === '1';
            sessionStorage.removeItem(LOGIN_PENDIENTE);
        } catch (error) { desdeLogin = privada(); }
        // No emitir desde iframes, restauraciones ni carcasas sin conexión.
        if (window.top === window && navigator.onLine && tipoNavegacion() !== 'back_forward'
                && ((privada() && desdeLogin) || document.getElementById('formLogin'))) {
            revision = Date.now() + ':' + Math.random();
            try { localStorage.setItem(CLAVE_REVISION, revision); } catch (error) {}
            canal?.postMessage(revision);
        }
        if (privada()) {
            // Un arranque sin red nunca toma HTML privado como acreditación:
            // entrar en la carcasa autorizada, conservando borradores y UUID.
            if (!navigator.onLine || revisionPendiente) comprobar({forzar: revisionPendiente, motivo: 'arranque_sin_red'});
            else if (tipoNavegacion() === 'back_forward') comprobar({restaurada: true, motivo: 'historial'});
            else { ultimaValidacion = Date.now(); registrar('pagina_servida', 'VALIDADA_POR_DJANGO', Date.now()); }
        } else if (publica()) comprobar({motivo: 'arranque_pwa'});
    });
    window.addEventListener('pagehide', evento => { suspender(); if (evento.persisted && privada()) ocultar(); });
    window.addEventListener('pageshow', evento => { if (evento.persisted) { revisarRevision(); comprobar({restaurada: true, motivo: 'restauracion'}); } });
    window.addEventListener('online', () => comprobar({motivo: 'reconexion'}));
    document.addEventListener('visibilitychange', () => {
        if (document.hidden) suspender();
        else { revisarRevision(); comprobar({restaurada: bloqueada(), motivo: 'regreso'}); }
    });
    setInterval(() => { if (!document.hidden && privada()) comprobar({motivo: 'periodica'}); }, 30000);
})();
