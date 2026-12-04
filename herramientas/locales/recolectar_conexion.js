/* Comparacion local 0-A / 60 / 0-B. Pegar en la consola de Personal.
 * No hace peticiones al instalarse. No guardar/compartir la consola completa.
 * Las rutas quedan en memoria; solo metricas/fase van a la clave propia v1.
 */
(() => {
    'use strict';
    if (location.origin !== 'http://127.0.0.1:8000' || location.pathname !== '/trabajadores/') {
        throw new Error('Abrir Personal en el servidor local antes de instalar el recolector.');
    }
    if (window.agroConexion) throw new Error('El recolector ya esta instalado en esta pestana.');
    const CLAVE = 'agrokodit.comparacion-conexiones.v1';
    const bloques = ['0-A', '60', '0-B'];
    const resultados = [];
    let detalle = null, parciales = [], fase = '0-A', estadoSerie = 'preparada';
    let motivo = '', estadoHTTP = null, persistencia = true, escrituraPermitida = true, aviso = false;
    let ocupado = false;
    let detenido = false;
    const mediana = valores => [...valores].sort((a, b) => a - b)[1];
    const redondear = valor => Math.round(valor * 100) / 100;

    function punto() {
        return {version: 1, estado: estadoSerie, fase, completados: resultados.length,
            muestras: [...resultados.flat(), ...parciales], motivo, estado_http: estadoHTTP};
    }
    function avisarMemoria() {
        persistencia = false;
        if (!aviso) console.warn('No se pudo guardar la comparacion. Los resultados siguen en memoria: exportalos antes de cerrar. No se repetiran peticiones.');
        aviso = true;
    }
    function guardar() {
        if (!escrituraPermitida) return;
        try { window.localStorage.setItem(CLAVE, JSON.stringify(punto())); persistencia = true; }
        catch (_) { avisarMemoria(); }
    }
    function valido(p) {
        const campos = ['bloque', 'endpoint', 'muestra', 'estado', 'duracion_ms', 'app_ms', 'orm'];
        const numero = n => typeof n === 'number' && Number.isFinite(n) && n >= 0;
        return p && Object.keys(p).length === 7 && Object.keys(p).every(k =>
            ['version', 'estado', 'fase', 'completados', 'muestras', 'motivo', 'estado_http'].includes(k))
            && p.version === 1 && ['preparada', 'en_curso', 'lista', 'completa', 'interrumpida'].includes(p.estado)
            && Number.isInteger(p.completados) && p.completados >= 0 && p.completados <= 3
            && (bloques.includes(p.fase) || p.fase === null && p.completados === 3)
            && ['', 'referencia_perdida', 'diagnostico_activo', 'respuesta_inesperada', 'error_red_o_lectura'].includes(p.motivo)
            && (p.estado_http === null || Number.isInteger(p.estado_http) && p.estado_http >= 0 && p.estado_http <= 599)
            && Array.isArray(p.muestras) && p.muestras.length >= p.completados * 8
            && p.muestras.length <= Math.min(24, p.completados * 8 + 8)
            && (p.estado !== 'completa' || p.completados === 3 && p.muestras.length === 24)
            && p.muestras.every((f, i) => f && Object.keys(f).length === campos.length
                && Object.keys(f).every(k => campos.includes(k)) && f.bloque === bloques[Math.floor(i / 8)]
                && f.endpoint === (i % 8 < 4 ? 'Personal' : 'Detalle') && f.muestra === i % 4 + 1
                && f.estado === 200 && numero(f.duracion_ms) && (f.app_ms === null || numero(f.app_ms))
                && (f.orm === null || Number.isInteger(f.orm) && f.orm >= 0));
    }

    let guardado = null;
    try { guardado = window.localStorage.getItem(CLAVE); }
    catch (_) { escrituraPermitida = false; avisarMemoria(); }
    if (guardado !== null) {
        detenido = true; // La referencia al trabajador nunca se restaura del almacenamiento.
        try {
            const previo = JSON.parse(guardado);
            if (!valido(previo)) throw new Error();
            for (let i = 0; i < previo.completados; i++) resultados.push(previo.muestras.slice(i * 8, i * 8 + 8));
            parciales = previo.muestras.slice(previo.completados * 8);
            fase = previo.fase; estadoHTTP = previo.estado_http;
            estadoSerie = previo.estado === 'completa' ? 'completa' : 'interrumpida';
            motivo = estadoSerie === 'completa' ? previo.motivo : 'referencia_perdida';
            guardar();
        } catch (_) {
            estadoSerie = 'interrumpida'; motivo = 'almacenamiento_invalido';
            escrituraPermitida = false; persistencia = false;
            console.warn('El punto guardado no es valido. Se conserva sin exportar contenido desconocido; no se enviaran peticiones.');
        }
        console.info('Comparacion recuperada para exportar. No se continuara con otro detalle. Exporta lo obtenido antes de borrar y preparar otra serie.');
    } else {
        const boton = document.querySelector('[data-detalle-personal]');
        detalle = new URL(boton?.getAttribute('data-detalle-personal') || '/', location.origin);
        if (detalle.origin !== location.origin || detalle.search || detalle.hash
                || !/^\/trabajadores\/[^/]+\/detalles\/$/.test(detalle.pathname)) {
            throw new Error('No hay un detalle permitido en esta pagina.');
        }
        guardar();
    }

    async function medir(bloque, endpoint, ruta, muestra) {
        const inicio = performance.now();
        const respuesta = await fetch(ruta, {
            method: 'GET', credentials: 'same-origin', redirect: 'manual', cache: 'no-store'
        });
        // Consumir todo el cuerpo; no interpretarlo, conservarlo ni exportarlo.
        await respuesta.arrayBuffer();
        const duracion = redondear(performance.now() - inicio);
        const cabecera = respuesta.headers.get('Server-Timing') || '';
        if (respuesta.headers.has('X-Agro-Diagnostico') || /(?:^|,)\s*diag_/i.test(cabecera)) {
            throw {motivo: 'diagnostico_activo', estado: respuesta.status};
        }
        const tipo = endpoint === 'Personal' ? 'text/html' : 'application/json';
        if (respuesta.status !== 200 || respuesta.redirected
                || !(respuesta.headers.get('Content-Type') || '').startsWith(tipo)) {
            throw {motivo: 'respuesta_inesperada', estado: respuesta.status};
        }
        const app = cabecera.match(/(?:^|,)\s*app;dur=(\d+(?:\.\d+)?)(?=\s*(?:,|;|$))/);
        const orm = cabecera.match(/(?:^|,)\s*orm;desc="(\d+) consultas"/);
        return {bloque, endpoint, muestra, estado: respuesta.status, duracion_ms: duracion,
            app_ms: app ? Number(app[1]) : null, orm: orm ? Number(orm[1]) : null};
    }

    const api = {
        async capturar(bloque) {
            if (ocupado || detenido || !detalle || bloque !== bloques[resultados.length]) {
                throw new Error('Bloque no disponible, en curso o captura detenida. No se envio nada.');
            }
            ocupado = true;
            const filas = [];
            parciales = filas; fase = bloque; estadoSerie = 'en_curso'; guardar();
            try {
                for (const [endpoint, ruta] of [['Personal', '/trabajadores/'], ['Detalle', detalle.href]]) {
                    for (let muestra = 1; muestra <= 4; muestra++) {
                        filas.push(await medir(bloque, endpoint, ruta, muestra));
                        guardar();
                    }
                }
                resultados.push(filas);
                parciales = []; fase = bloques[resultados.length] || null;
                estadoSerie = resultados.length === 3 ? 'completa' : 'lista'; guardar();
                console.table(filas);
                return JSON.parse(JSON.stringify(filas));
            } catch (error) {
                detenido = true; // No reintentar ni repetir una primera muestra silenciosamente.
                console.table(filas);
                // No propagar excepciones de fetch: pueden incluir rutas personales.
                console.warn('Captura incompleta. No repetir el bloque sin revisar la causa.');
                const conocido = ['diagnostico_activo', 'respuesta_inesperada'].includes(error?.motivo);
                motivo = conocido ? error.motivo : 'error_red_o_lectura';
                estadoHTTP = conocido ? error.estado : null;
                estadoSerie = 'interrumpida'; guardar();
                return {bloque, incompleto: true, muestras: filas,
                    motivo, estado: estadoHTTP};
            } finally {
                ocupado = false;
            }
        },
        estado() {
            return {estado: estadoSerie, fase, muestras: punto().muestras.length, persistencia};
        },
        exportar() {
            return JSON.parse(JSON.stringify({...punto(), persistencia, resumen: api.resumen()}));
        },
        borrar() {
            if (ocupado) { console.warn('Hay una captura en curso. No se borro nada.'); return false; }
            try { window.localStorage.removeItem(CLAVE); }
            catch (_) { avisarMemoria(); return false; }
            resultados.length = 0; parciales = []; detalle = null; detenido = true;
            estadoSerie = 'interrumpida'; motivo = 'datos_borrados'; fase = null;
            delete window.agroConexion;
            console.info('Solo se borraron los datos de esta comparacion. No se enviaron peticiones.');
            return true;
        },
        resultados() {
            return JSON.parse(JSON.stringify(resultados.flat()));
        },
        resumen() {
            return resultados.flatMap(filas => ['Personal', 'Detalle'].map(endpoint => {
                const propias = filas.filter(fila => fila.endpoint === endpoint);
                const posteriores = propias.slice(1);
                return {bloque: propias[0].bloque, endpoint,
                    primera_ms: propias[0].duracion_ms,
                    mediana_posteriores_ms: mediana(posteriores.map(fila => fila.duracion_ms)),
                    primera_app_ms: propias[0].app_ms,
                    mediana_app_posteriores_ms: posteriores.every(fila => fila.app_ms !== null)
                        ? mediana(posteriores.map(fila => fila.app_ms)) : null};
            }));
        }
    };
    window.agroConexion = Object.freeze(api);
    if (!detenido) console.info('Recolector preparado: mismo detalle, ocho GET por bloque; aun no se enviaron solicitudes.');
})();
