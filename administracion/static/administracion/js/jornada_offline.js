/* Los pendientes pertenecen a una cuenta y solo se borran tras un acuse explícito. */
(() => {
    'use strict';
    const NOMBRE = 'agrokodit-jornada-v1';
    let base, paquete = null, propietario = null, csrf = null, preparando = false, sincronizando = false;
    let desconectada = !navigator.onLine, capturando = false, inicializada, enCurso = null;
    const bloqueos = new Map(), ultimasLocales = new Map();
    const operacionesEnCurso = new Set();
    const esperasServidor = new Map();
    const reintentosInciertos = new Set();
    const reintentosOnline = new Map(), propietariosUUID = new Map();
    const borradores = new Map();
    let actualizando = null, ultimaActualizacion = 0, revisionPendiente = false, revisionProgramada = null;
    let capturaEnEspera = false, resumenPendiente = false, ultimoResumen = -Infinity;
    let recursosListos = false, tareaRecursos = null, controladorVerificado = null, workerRevisado = false;
    let falloPreparacion = false, iniciando = true;
    let diaPantalla, diaSeleccion, cambioEnCurso = false, requiereRevision = false, fechaServidor;
    const hoyChile = () => fechaClaveChile(Date.now());

    // El servidor vuelve a renderizar formularios, UUID y autorizaciones
    // una vez por cambio real de día. Nunca navegar en medio de una escritura.
    function revisarDia() {
        const hoy = hoyChile();
        const aviso = document.getElementById('cambioJornada');
        if (!aviso || !diaPantalla) return true;
        if (cambioEnCurso) return false;
        if (hoy === diaPantalla && (!fechaServidor || fechaServidor === hoy) && !requiereRevision) return true;
        requiereRevision = true;
        aviso.hidden = false;
        const filtro = document.getElementById('diaOperativo');
        if (filtro) filtro.max = hoy;
        const recientes = document.getElementById('listaReciente');
        if (recientes) recientes.textContent = 'Actualiza la jornada para ver las entregas de hoy.';
        const panel = document.getElementById('panelProduccionCuadrilla');
        if (panel) panel.querySelectorAll('button[type=submit]').forEach(b => b.disabled = true);
        const texto = aviso.querySelector('span');
        texto.textContent = 'Cambió la fecha en Chile. Conéctate para actualizar la jornada. Se conservan los pendientes.';
        const boton = aviso.querySelector('button');
        boton.disabled = !navigator.onLine;
        if (!navigator.onLine) {
            if (vigente() && autorizacionesActuales())
                texto.textContent = 'Nuevo día. Solo puedes usar el catálogo firmado vigente. Conéctate para actualizarlo.';
            return false;
        }
        if (selector.value || capturando || sincronizando ||
            document.querySelector('#revisionBin[open], #revisionBin[aria-busy=true], #videoQR:not([hidden])')) {
            texto.textContent = 'Cambió el día. Revisa tu selección y cancela la operación anterior antes de actualizar.';
            return false;
        }
        cambioEnCurso = true;
        texto.textContent = 'Comprobando la fecha de la jornada…';
        (async () => {
            try {
                await inicializada;
                const estado = await peticion(ui.dataset.estado);
                if (!estado.respuesta.ok || estado.datos.propietario !== propietario)
                    throw Error('Comprueba tu sesión antes de actualizar.');
                if (estado.datos.fecha_operativa !== hoy)
                    throw Error('La fecha del dispositivo y la de Chile no coinciden. Revisa tu reloj antes de registrar.');
                if (selector.value || capturando || sincronizando)
                    throw Error('Revisa la operación en curso y vuelve a actualizar.');
                const url = new URL(formulario.action);
                url.search = location.search;
                if (panel?.dataset.grupo) url.searchParams.set('cuadrilla', panel.dataset.grupo);
                if (filtro && (filtro.value !== diaPantalla || filtro.dataset.explicita))
                    url.searchParams.set('fecha', filtro.value);
                else url.searchParams.delete('fecha');
                const grupo = document.getElementById('grupoRegistro');
                if (grupo) url.searchParams.set('grupo', grupo.value);
                location.replace(url);
            } catch (error) {
                texto.textContent = error.message;
                cambioEnCurso = false;
            }
        })();
        return false;
    }

    function vigilarDia() {
        diaPantalla = formulario.elements.fecha_operativa?.value || hoyChile();
        diaSeleccion = selector.value ? diaPantalla : null;
        const aviso = document.getElementById('cambioJornada');
        if (!aviso) return;
        aviso.querySelector('button').onclick = revisarDia;
        const dia = document.getElementById('diaOperativo');
        if (dia && new URL(location.href).searchParams.has('fecha')) dia.dataset.explicita = 'si';
        if (dia) dia.addEventListener('change', () => { dia.dataset.explicita = 'si'; });
        document.getElementById('calendario')?.addEventListener('click', evento => {
            if (dia && evento.target.closest('button') && evento.currentTarget.hidden) dia.dataset.explicita = 'si';
        });
        for (const evento of ['pageshow', 'online', 'focus']) window.addEventListener(evento, revisarDia);
        document.addEventListener('visibilitychange', () => { if (!document.hidden) revisarDia(); });
        selector.addEventListener('change', () => {
            if (!selector.value) diaSeleccion = null;
            else if (!diaSeleccion) diaSeleccion = hoyChile();
        });
        const impedir = evento => {
            if (revisarDia()) return;
            // No trasladar una selección anterior. El catálogo ya firmado sigue siendo
            // válido dentro de su intervalo original, exclusivamente para entregas.
            if (evento.target === formulario && !navigator.onLine && diaSeleccion === hoyChile()
                && vigente() && autorizacionesActuales() && Date.now() >= Date.parse(paquete.jornada.desde)) return;
            evento.preventDefault();
            evento.stopImmediatePropagation();
            if (evento.target === formulario) {
                const caja = document.getElementById('errorRegistroCosecha');
                caja.textContent = 'Cambió el día. Revisa la fecha y selecciona de nuevo al trabajador.';
                caja.hidden = false;
            }
            aviso.focus();
        };
        document.addEventListener('submit', evento => {
            if (evento.target.matches('#formRegistroCosecha, .formBinCuadrilla')) impedir(evento);
        }, true);
        revisarDia();
    }
    // Modificar solo la operación implicada. Otra pestaña puede tener su propio borrador.
    function persistirBorrador(cuenta, ficha, retirar = false) {
        return transaccion('meta', 'readwrite', tienda => {
            const clave = 'borradores:' + cuenta;
            const consulta = tienda.get(clave);
            consulta.onsuccess = () => {
                const anteriores = consulta.result || [];
                const otros = anteriores.filter(b => b.uuid !== ficha.uuid || b.qr !== ficha.qr);
                if (retirar && otros.length === anteriores.length) return;
                if (!retirar) otros.push(ficha);
                if (otros.length) tienda.put(otros, clave);
                else tienda.delete(clave);
            };
        });
    }
    async function retirarConfirmado(cuenta, ficha) {
        await persistirBorrador(cuenta, ficha, true);
        if (cuenta !== document.body.dataset.qrPropio || borradores.get(ficha.qr)?.uuid !== ficha.uuid) return;
        borradores.delete(ficha.qr);
        reintentosOnline.delete(ficha.qr);
        reintentosInciertos.delete(ficha.qr);
        propietariosUUID.delete(ficha.uuid);
    }
    let conservacion;
    async function conservarEdicion() {
        // El capacho automático y el UUID del formulario no prueban intención de envío.
        const cuenta = document.body.dataset.qrPropio;
        const qr = datosOnline?.[selector.value]?.qr_uuid;
        const cantidad = document.getElementById('id_cantidad');
        if (cuenta && qr && !cantidad.readOnly && cantidad.value && !reintentosOnline.has(qr)) {
            await persistirBorrador(cuenta, {qr, uuid: claveOperacion(qr), dia: diaSeleccion,
                cantidad: cantidad.value, estado: 'editado'});
        }
    }
    async function volverAlLogin(forzar = false, destino = null) {
        await conservacion;
        await conservarEdicion();
        // Una respuesta de permisos no debe producir un bucle entre login y panel.
        try {
            const anterior = Number(sessionStorage.getItem('agrokodit-login-jornada') || 0);
            if (!forzar && Date.now() - anterior < 60000) return;
            sessionStorage.setItem('agrokodit-login-jornada', String(Date.now()));
        } catch (error) { /* La navegación no depende de este almacenamiento auxiliar. */ }
        location.replace(destino || ui.dataset.login);
    }
    function claveOperacion(qr) {
        const campo = document.getElementById('id_entrega_uuid');
        let clave = reintentosOnline.get(qr) || campo.value || uuid();
        if (propietariosUUID.has(clave) && propietariosUUID.get(clave) !== qr) clave = uuid();
        propietariosUUID.set(clave, qr); campo.value = clave;
        return clave;
    }
    const acusesMemoria = new Set();
    let temporizadorReintento = null, numeroReintento = 0;
    const canalCola = typeof BroadcastChannel !== 'undefined' ? new BroadcastChannel('agrokodit-pendientes') : null;
    const uuid = () => crypto.randomUUID();
    const abrir = () => base || (base = new Promise((resolve, reject) => {
        const solicitud = indexedDB.open(NOMBRE, 1);
        let vencida = false;
        const reloj = setTimeout(() => { vencida = true; base = null; reject(new Error('IndexedDB no respondió en 10 segundos. Los pendientes no se han borrado. Cierra otras pestañas de AgroKODIT y vuelve a abrir esta pantalla.')); }, 10000);
        solicitud.onupgradeneeded = () => {
            solicitud.result.createObjectStore('jornadas', {keyPath: 'propietario'});
            solicitud.result.createObjectStore('pendientes', {keyPath: 'uuid'});
            solicitud.result.createObjectStore('meta');
        };
        solicitud.onsuccess = () => { clearTimeout(reloj); if (vencida) solicitud.result.close(); else resolve(solicitud.result); };
        solicitud.onblocked = () => diagnostico('IndexedDB está bloqueado por otra pestaña. No borres los datos del sitio.');
        solicitud.onerror = () => { clearTimeout(reloj); base = null; reject(new Error('No se pudo abrir el almacenamiento local. Los pendientes se conservan.')); };
    }));
    async function transaccion(almacen, modo, operacion) {
        const db = await abrir();
        return new Promise((resolve, reject) => {
            const tx = db.transaction(almacen, modo), tienda = tx.objectStore(almacen);
            let valor, fallo;
            const reloj = setTimeout(() => { fallo = new Error('IndexedDB no completó la operación. No borres datos ni vuelvas a registrar la misma entrega.'); try { tx.abort(); } catch (error) {} reject(fallo); }, 10000);
            tx.oncomplete = () => { clearTimeout(reloj); resolve(valor); };
            tx.onabort = tx.onerror = () => { clearTimeout(reloj); reject(fallo || new Error('No se pudo completar la operación de almacenamiento local.')); };
            operacion(tienda, resultado => { valor = resultado; }, (error) => { fallo = error; tx.abort(); });
        });
    }
    const leer = (almacen, clave) => transaccion(almacen, 'readonly', (s, fin) => { const r = s.get(clave); r.onsuccess = () => fin(r.result); });
    const todos = () => transaccion('pendientes', 'readonly', (s, fin) => { const r = s.getAll(); r.onsuccess = () => fin(r.result); });
    const guardar = (almacen, valor, clave) => transaccion(almacen, 'readwrite', s => clave === undefined ? s.put(valor) : s.put(valor, clave));
    let ui, selector, formulario, mensaje, opcionesOnline, datosOnline, publica;
    let ultimoAviso = '', instanteAviso = 0;
    const avisar = (texto, tipo, mensajeSimple, claveAviso = '') => {
        mensaje.textContent = texto;
        if (/^(Sincronizando|Registrando|Preparando|Se conservan)/i.test(texto)) return;
        const error = tipo ? tipo === 'error' : /HTTP|error|no se pudo|no respondió|rechaz|inicia sesión|no pertenece|Espera \d|caduc|no hay confirmación/i.test(texto);
        const pendiente = /pendiente|sin conexión/i.test(texto);
        const exito = tipo ? tipo === 'exito' : /confirmada|confirmadas|preparada|Respaldo descargado/i.test(texto) && !error && !/^0 entregas/.test(texto);
        let simple = error ? (/401|403|sesión|CSRF/i.test(texto) ? 'Vuelve a iniciar sesión para continuar. Tus pendientes se conservan.' : /Espera \d/i.test(texto) ? 'Espera un momento antes de registrar otra entrega de este trabajador.' :
            /HTTP 5\d\d/i.test(texto) ? 'El servidor no está disponible. Tus operaciones siguen guardadas; volveremos a intentar.' :
            /no se pudo contactar|no respondió/i.test(texto) ? 'No se pudo conectar con el servidor. Tus operaciones siguen guardadas; volveremos a intentar.' :
            /HTTP 400|HTTP 409|rechaz/i.test(texto) ? 'Hay una operación que requiere revisión. Se conserva en Pendientes.' :
            /confirmación|confirmó|UUID/i.test(texto) ? 'El servidor no confirmó la operación. Sigue pendiente; no la registres otra vez.' : 'No se pudo completar la operación. Tus pendientes se conservan; abre Opciones para revisar.') :
            /Entrega confirmada/i.test(texto) ? (tipo === 'aviso' ? 'Entrega confirmada. Falta actualizar este dispositivo; no la registres otra vez.' : 'Entrega registrada.') : /entregas confirmadas/i.test(texto) ? (/^0 entregas/.test(texto) ? 'Hay entregas pendientes de revisión.' : tipo === 'aviso' ? 'Se confirmaron entregas; quedan pendientes por revisar.' : 'Sincronización completada.') :
            /preparada/i.test(texto) ? 'Jornada preparada.' : /Respaldo descargado/i.test(texto) ? 'Respaldo guardado.' : pendiente ? 'Entrega guardada sin conexión, pendiente de sincronización.' : texto;
        if (mensajeSimple) simple = mensajeSimple;
        if (/UUID|IndexedDB|JSON|HTTP|firma/i.test(simple)) simple = 'Abre Opciones para revisar. Tus pendientes se conservan.';
        const identificadorAviso = simple + '|' + claveAviso;
        if (identificadorAviso === ultimoAviso && Date.now() - instanteAviso < 15000) return;
        ultimoAviso = identificadorAviso; instanteAviso = Date.now();
        const aviso = document.getElementById('avisoJornada');
        if (!aviso || !window.bootstrap) return;
        aviso.className = 'toast border-0 ' + (error ? 'text-bg-danger' : exito ? 'text-bg-success' : 'text-bg-warning');
        document.getElementById('textoAvisoJornada').textContent = simple;
        bootstrap.Toast.getOrCreateInstance(aviso, {delay: 9500}).show();
    };
    function diagnostico(texto) {
        const lista = document.getElementById('diagnosticoSincronizacion');
        if (!lista) return;
        const fila = document.createElement('li'); fila.textContent = new Date().toLocaleTimeString() + ' · ' + texto;
        lista.append(fila); while (lista.children.length > 12) lista.firstElementChild.remove();
    }
    function nombreEntrega(entrega) {
        if (entrega.tipo === 'bin') return 'Bin · ' + entrega.nombre;
        const actual = paquete && paquete.jornada.trabajadores.find(t => t.qr === entrega.qr);
        return nombreVisible(entrega.nombre) || nombreVisible(actual && actual.nombre) || 'Nombre no disponible. Actualiza los datos con conexión.';
    }
    const nombreVisible = nombre => nombre && !/^Trabajador [0-9a-f]{8}$/i.test(nombre) ? nombre : '';
    const descripcionEstado = entrega => enCurso === entrega.uuid ? 'Sincronizando' :
        tieneAcuse(entrega) ? 'Confirmado; falta actualizar este dispositivo' :
        ({autenticacion: 'Requiere nueva autenticación', rechazado: 'Rechazado; conservado para revisión', pendiente: 'Pendiente'}[entrega.estado] || 'Pendiente');
    const tieneAcuse = entrega => entrega.acuse_uuid === entrega.uuid || acusesMemoria.has(entrega.uuid);
    const notificarCola = () => { if (canalCola) canalCola.postMessage({tipo: 'cola_actualizada'}); };
    const vigente = (contexto = paquete) => window.PlazoAgro?.vigente() && contexto?.marca === PlazoAgro.marca && Date.now() < Date.parse(contexto.jornada.hasta);
    const autorizacionesActuales = (contexto = paquete) => contexto && contexto.jornada.regla_autorizacion === 2 &&
        Array.isArray(contexto.jornada.cuarteles_autorizados);
    function autorizadoLocal(item, contexto = paquete) {
        if (!item || !autorizacionesActuales(contexto)) return false;
        if (item.cuadrilla) return (contexto.jornada.cuadrillas || []).some(grupo =>
            grupo.id === item.cuadrilla && String(grupo.cuartel_id) === String(item.cuartel_id));
        return contexto.jornada.cuarteles_autorizados.some(id => String(id) === String(item.cuartel_id));
    }
    const disponiblesLocales = () => vigente() && autorizacionesActuales() ? paquete.jornada.trabajadores.filter(item => autorizadoLocal(item)) : [];
    const cantidadEntrega = entrega => entrega.cantidad === undefined ? 1 : entrega.cantidad;
    const fechaChile = fecha => new Date(fecha).toLocaleString('es-CL', {timeZone: 'America/Santiago'});
    const usarCatalogo = () => publica || desconectada || !navigator.onLine;
    function datosTrabajador(item) {
        return {trabajador: item.qr, qr_uuid: item.qr, nombre: nombreVisible(item.nombre) || 'Nombre no disponible; actualiza los datos.',
            predio: item.predio || 'Nombre del predio no descargado.', cuartel: item.cuartel || 'Nombre del cuartel no descargado.', huerto: item.huerto || 'Nombre del huerto no descargado.',
            tipo_unidad: 'CAPACHO', unidad: 'Capachos',
            cuartel_id: String(item.cuartel_id), cuadrilla_id: item.cuadrilla || null, cuadrilla_nombre: item.cuadrilla_nombre, aporte: item.modalidad === 'COLECTIVO_BIN'};
    }
    async function cierresLocales(items, contexto) {
        const fecha = hoyChile();
        const grupos = new Set(items.map(t => t.cuadrilla).filter(Boolean));
        const cerrados = new Set();
        await Promise.all(Array.from(grupos, async grupo => {
            if (await leer('meta', claveCierre(contexto.jornada.propietario, grupo, fecha))) cerrados.add(grupo);
        }));
        return cerrados;
    }
    const sinAsignacion = 'No se encontró una asignación disponible para esta persona. Conéctate para actualizar la jornada.';
    function avisoCierre(item) {
        return item?.cuadrilla_nombre ? 'La jornada de ' + item.cuadrilla_nombre + ' del ' +
            hoyChile().split('-').reverse().join('/') + ' ya está cerrada.' : 'La jornada ya está cerrada.';
    }
    async function identificar(qr) {
        await inicializada;
        if (!vigente()) throw new Error('La jornada no está lista. Conéctate para actualizarla; los pendientes se conservan.');
        if (!autorizacionesActuales()) throw new Error('Actualiza las autorizaciones con conexión antes de registrar. Tus pendientes se conservan.');
        const item = paquete.jornada.trabajadores.find(t => t.qr === qr.toLowerCase());
        if (!autorizadoLocal(item)) throw new Error(sinAsignacion);
        const contexto = paquete;
        if ((await cierresLocales([item], contexto)).size) throw new Error(avisoCierre(item));
        if (contexto !== paquete || !vigente()) throw new Error('Revisa la jornada antes de continuar.');
        return datosTrabajador(item);
    }
    async function buscarLocal(consulta) {
        if (!vigente()) throw new Error('La jornada venció o no está preparada. Conéctate para actualizar los datos; tus pendientes se conservan.');
        if (!autorizacionesActuales()) throw new Error('Actualiza las autorizaciones con conexión antes de buscar. Tus pendientes se conservan.');
        const contexto = paquete;
        const cuenta = document.body.dataset.qrPropio;
        if (cuenta && cuenta !== paquete.jornada.propietario) throw new Error('La jornada guardada pertenece a otra cuenta. Inicia sesión y prepara tus datos con conexión.');
        const normalizar = texto => texto.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase('es');
        const rut = consulta.replace(/[.\s-]/g, '').toUpperCase();
        const esRut = /^[0-9]{1,8}[0-9K]$/.test(rut);
        let huella;
        if (esRut) {
            if (!paquete.jornada.busqueda_sal || !crypto.subtle) throw new Error('Actualiza los datos con conexión para buscar por RUT. Mientras tanto, busca por nombre.');
            const bytes = new TextEncoder().encode(paquete.jornada.busqueda_sal + ':' + rut);
            huella = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)), n => n.toString(16).padStart(2, '0')).join('');
        }
        if (contexto !== paquete) return buscarLocal(consulta);
        const palabras = normalizar(consulta).split(/\s+/);
        const candidatos = disponiblesLocales().filter(item => esRut ? item.rut_busqueda === huella :
            palabras.every(p => normalizar(nombreVisible(item.nombre) || '').includes(p)));
        const cerrados = await cierresLocales(candidatos, contexto);
        if (contexto !== paquete || !vigente()) throw new Error('Revisa la jornada antes de continuar.');
        const encontrados = candidatos.filter(t => !cerrados.has(t.cuadrilla)).slice(0, 20);
        return {trabajadores: encontrados.map(datosTrabajador), mensaje: encontrados.length ? '' : cerrados.size ? avisoCierre(cerrados.size === 1 && candidatos[0]) : sinAsignacion};
    }
    async function buscar(consulta, url) {
        await inicializada;
        if (consulta.trim().length < 2 || consulta.length > 80) throw new Error('Escribe al menos dos letras del nombre o el RUT completo.');
        if (desconectada || !navigator.onLine) return buscarLocal(consulta.trim());
        try {
            await comprobarSesion();
            const {respuesta, datos} = await peticion(url, {method: 'POST', headers: {'X-CSRFToken': csrf},
                body: new URLSearchParams({consulta: consulta.trim()})});
            if (!respuesta.ok) {
                if (respuesta.status === 401) await volverAlLogin();
                throw new Error(respuesta.status === 400 ? datos.error : [401, 403].includes(respuesta.status) ? 'Inicia sesión de nuevo para buscar trabajadores. Tus pendientes se conservan.' :
                    'No se pudo consultar a los trabajadores. Reintenta en un momento.');
            }
            if (!datos.trabajadores.length && !/cerrada/i.test(datos.mensaje)) datos.mensaje = sinAsignacion;
            // La pantalla pública usa claves QR locales, nunca el RUT como autorización.
            if (usarCatalogo()) datos.trabajadores = datos.trabajadores.map(item => ({...item, trabajador: item.qr_uuid}));
            return datos;
        } catch (error) {
            if (error.red && vigente()) return buscarLocal(consulta.trim());
            if (error.red) throw new Error('No se pudo conectar. Necesitas una jornada preparada para buscar sin internet.');
            if (error.estado === 'autenticacion') throw new Error('Inicia sesión de nuevo para buscar trabajadores. Tus pendientes se conservan.');
            if (error.http) throw new Error('No se pudo comprobar la sesión. Reintenta en un momento; tus pendientes se conservan.');
            throw error;
        }
    }
    function catalogo() {
        if (!selector || (selector.value && (requiereRevision || diaPantalla !== hoyChile()))) return;
        // No reconstruir el selector mientras se está confirmando una captura.
        if (capturando || operacionesEnCurso.size) return;
        if (selector.value) {
            if (usarCatalogo() === (selector.value === document.getElementById('id_trabajador_qr').value)) return;
            document.dispatchEvent(new Event('descartar-seleccion'));
        }
        const seleccion = selector.value;
        if (usarCatalogo()) {
            selector.replaceChildren(new Option('Selecciona un trabajador de la jornada', ''));
            document.dispatchEvent(new CustomEvent('catalogo-offline', {detail: disponiblesLocales().map(datosTrabajador)}));
            for (const item of disponiblesLocales()) {
                selector.add(new Option(nombreVisible(item.nombre) || 'Nombre no disponible; actualiza los datos.', item.qr));
            }
            selector.value = Array.from(selector.options).some(o => o.value === seleccion) ? seleccion : '';
        } else {
            selector.replaceChildren(...opcionesOnline.map(o => o.cloneNode(true)));
            // Una renovación puede incorporar trabajadores ausentes en el HTML inicial.
            if (vigente() && autorizacionesActuales()) {
                const datos = disponiblesLocales().map(datosTrabajador);
                document.dispatchEvent(new CustomEvent('catalogo-offline', {detail: datos}));
                for (const item of datos) {
                    if (!Array.from(selector.options).some(o => datosOnline[o.value] && datosOnline[o.value].qr_uuid === item.qr_uuid)) selector.add(new Option(item.nombre, item.trabajador));
                    datosOnline[item.trabajador] = item;
                }
            }
            selector.value = Array.from(selector.options).some(o => o.value === seleccion) ? seleccion : '';
        }
        selector.dispatchEvent(new Event('change'));
        if (usarCatalogo()) document.getElementById('verQR').hidden = true;
    }
    let conexionIncierta = false;
    function actualizarConexion(recuperada = false) {
        const indicador = document.getElementById('conexionVisible');
        if (!indicador) return;
        const sinRed = !navigator.onLine;
        indicador.textContent = sinRed ? 'Sin conexión' : recuperada ? 'Red recuperada · Sin verificar' :
            conexionIncierta ? 'Conexión sin verificar' : 'En línea';
        indicador.dataset.estado = sinRed || conexionIncierta ? 'atencion' : 'lista';
    }
    document.addEventListener('agro-conexion-incierta', () => { conexionIncierta = true; actualizarConexion(); });
    document.addEventListener('agro-servidor-disponible', () => { conexionIncierta = false; actualizarConexion(); });
    // Solo presentación. El envío, el cierre y la recuperación siempre leen IndexedDB.
    const filasCola = new Map();
    let totalGrupo = 0, sinReferencia = 0, confirmadosLocales = 0;
    function mostrarTotales() {
        const pendientes = filasCola.size - confirmadosLocales;
        const conexion = document.getElementById('conexionVisible').textContent;
        const preparacion = document.getElementById('preparacionVisible').textContent;
        document.getElementById('estadoJornada').textContent =
            `${conexion} · ${preparacion} · Pendientes: ${pendientes}` +
            (confirmadosLocales ? ` · Confirmados por actualizar: ${confirmadosLocales}` : '');
        document.getElementById('contadorPendientes').textContent = pendientes;
        document.getElementById('sinPendientes').hidden = filasCola.size > 0;
        const porCuadrilla = totalGrupo + (sinReferencia ? ' (+ ' + sinReferencia + ' sin referencia)' : '');
        document.dispatchEvent(new CustomEvent('jornada-pendientes', {detail: {pendientes, porCuadrilla}}));
    }
    function retirarFila(clave) {
        const fila = filasCola.get(clave);
        if (!fila) return;
        fila.item.remove();
        filasCola.delete(clave);
        if (fila.confirmada) confirmadosLocales--;
        else {
            if (fila.grupo) totalGrupo--;
            if (fila.incierta) sinReferencia--;
        }
        mostrarTotales();
    }
    async function estadoUI() {
        mostrarCola((await todos()).filter(p => p.propietario === propietario));
    }
    function mostrarCola(propios) {
        propios.sort((a, b) => a.fecha.localeCompare(b.fecha));
        document.dispatchEvent(new CustomEvent('bines-pendientes', {detail: propios.filter(
            p => p.tipo === 'bin' && !tieneAcuse(p)).map(p => ({grupo:p.cuadrilla, fecha:p.fecha, uuid:p.uuid, error:p.error}))}));
        const panel = document.getElementById('panelProduccionCuadrilla');
        filasCola.clear();
        totalGrupo = sinReferencia = confirmadosLocales = 0;

        // Resumen visible; el estado completo se conserva para soporte y accesibilidad.
        actualizarConexion();
        const preparacionVisible = document.getElementById('preparacionVisible');
        const cuentaVisible = document.body.dataset.qrPropio;
        const datosListos = vigente() && autorizacionesActuales() && typeof paquete.firma === 'string' && paquete.firma.length > 0
            && Array.isArray(paquete.jornada.trabajadores) && Array.isArray(paquete.jornada.cuadrillas)
            && paquete.jornada.propietario === propietario && (!cuentaVisible || cuentaVisible === propietario);
        const comprobando = iniciando || preparando || tareaRecursos;
        const caducada = paquete && !vigente();
        const desactualizada = requiereRevision || (paquete?.jornada.fecha_operativa && paquete.jornada.fecha_operativa !== hoyChile());
        const completa = recursosListos && datosListos && !comprobando && !falloPreparacion && !desactualizada;
        preparacionVisible.textContent = comprobando ? 'Comprobando disponibilidad sin conexión' :
            caducada ? 'Autorización vencida. Conéctate para renovarla' :
            desactualizada ? 'Actualiza la nueva jornada con conexión' :
            completa ? 'Listo para trabajar sin conexión' :
            falloPreparacion && navigator.onLine ? 'No se pudieron actualizar los datos. Reintenta desde Opciones' :
            'Actualiza los datos con conexión';
        preparacionVisible.dataset.estado = completa ? 'lista' : 'atencion';
        const reintentar = document.getElementById('reintentarModoOffline');
        if (reintentar) { reintentar.hidden = Boolean(comprobando || completa); reintentar.disabled = preparando || Boolean(tareaRecursos) || !navigator.onLine; }
        document.getElementById('avisoOtrasCuentas').hidden = true;
        document.getElementById('revisarOpciones').hidden = true;
        const diagnostico = paquete && paquete.diagnostico;
        const descargados = paquete ? paquete.jornada.trabajadores.length : 0;
        document.getElementById('diagnosticoJornada').textContent = !paquete ? 'Prepara la jornada para descargar trabajadores autorizados.' :
            `Trabajadores disponibles offline: ${descargados}. ` + (diagnostico ?
                `Autorizados activos: ${diagnostico.autorizados}; sin cuartel: ${diagnostico.sin_cuartel}; unidad no disponible offline: ${diagnostico.otra_unidad_o_modalidad}; configuración pendiente: ${diagnostico.configuracion_invalida}.` : 'Renueva para obtener el diagnóstico de asignaciones.') +
            (descargados === 0 ? ' No se descargaron trabajadores: revisa las asignaciones y las unidades de cosecha en administración.' : '');
        const lista = document.getElementById('listaPendientes'); lista.replaceChildren();
        const soportePendientes = document.getElementById('diagnosticosPendientes'); soportePendientes.replaceChildren();
        const textoSoporte = texto => String(texto)
            .replace(/mongodb(?:\+srv)?:\/\/\S+/gi, '[conexión protegida]')
            .replace(/["']?\b(firma|csrfmiddlewaretoken|csrftoken|password|token)["']?\s*[:=]\s*["']?[^\s,"']+/gi, '$1=[protegido]')
            .replace(/[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}/gi, '[identificador protegido]')
            .replace(/\b\d{1,2}(?:\.\d{3}){2}-[0-9kK]\b|\b\d{7,8}-[0-9kK]\b/g, '[dato protegido]');
        for (const entrega of propios) {
            const item = document.createElement('li'); item.className = 'list-group-item pendiente-fila';
            const cabecera = document.createElement('div'); cabecera.className = 'pendiente-cabecera';
            const nombre = document.createElement('span'); nombre.className = 'pendiente-nombre'; nombre.textContent = nombreEntrega(entrega);
            const estado = document.createElement('span'); estado.className = 'pendiente-estado';
            estado.dataset.estado = ['rechazado', 'autenticacion'].includes(entrega.estado) ? 'atencion' : 'normal';
            estado.textContent = /jornada .*cerrada/i.test(entrega.error || '') ? 'Jornada cerrada · Revisar' : enCurso === entrega.uuid ? 'Enviando' : tieneAcuse(entrega) ? 'Confirmada' : ({autenticacion: 'Inicia sesión', rechazado: 'Revisar', pendiente: 'Por enviar'}[entrega.estado] || 'Por enviar');
            const confirmada = tieneAcuse(entrega);
            const incierta = entrega.cuadrilla === undefined || !Number.isFinite(Date.parse(entrega.fecha));
            const grupo = panel && !incierta && entrega.cuadrilla === panel.dataset.grupo &&
                fechaClaveChile(entrega.fecha) === panel.dataset.fecha;
            filasCola.set(entrega.uuid, {item, estado, confirmada, incierta, grupo});
            if (confirmada) confirmadosLocales++;
            else if (incierta) sinReferencia++;
            else if (grupo) totalGrupo++;
            cabecera.append(nombre, estado);
            const fecha = document.createElement('span'); fecha.className = 'pendiente-fecha';
            const momento = new Date(entrega.fecha);
            fecha.textContent = `${cantidadEntrega(entrega)} ${entrega.tipo === 'bin' ? 'bin' : 'capacho'} · ${Number.isFinite(momento.getTime()) ? momento.toLocaleString('es-CL', {timeZone: 'America/Santiago', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'}) : 'Fecha por revisar'}`;
            item.append(cabecera, fecha); lista.append(item);
            if (entrega.error) { const detalleError = document.createElement('details'); const titulo = document.createElement('summary'); titulo.textContent = 'Incidencia: ' + nombreEntrega(entrega); const cuerpo = document.createElement('p'); cuerpo.textContent = fechaChile(entrega.fecha) + ' · ' + descripcionEstado(entrega) + '. ' + textoSoporte(entrega.error); detalleError.append(titulo, cuerpo); soportePendientes.append(detalleError); }
            if (entrega.revision && !/jornada .*cerrada/i.test(entrega.error || '')) {
                const detalle = document.createElement('p'); detalle.className = 'mb-0';
                detalle.textContent = entrega.revision.actual
                    ? 'Cambió la asignación o sus condiciones. Consulta a administración.'
                    : 'El trabajador ya no está autorizado para esta jornada. Solicita revisión a administración.';
                const revision = document.createElement('details'); const titulo = document.createElement('summary'); titulo.textContent = 'Revisar asignación'; revision.append(titulo, detalle); soportePendientes.append(revision);
            }
        }
        mostrarTotales();
        document.getElementById('prepararJornada').disabled = preparando || !navigator.onLine;
        document.getElementById('sincronizarEntregas').disabled = sincronizando || propios.length === 0;
        document.getElementById('sincronizarEntregas').textContent = sincronizando ? 'Sincronizando…' : 'Sincronizar pendientes';
    }
    async function peticion(ruta, opciones = {}) {
        const abortar = new AbortController(), tiempo = setTimeout(() => abortar.abort(), 15000);
        const metodo = opciones.method || 'GET';
        diagnostico(metodo + ' ' + new URL(ruta, location.href).pathname + ': enviando solicitud (límite 15 segundos).');
        try {
            const respuesta = await fetch(ruta, {credentials: 'same-origin', cache: 'no-store', redirect: 'manual',
                ...opciones, signal: abortar.signal, headers: {'Accept': 'application/json', ...opciones.headers}});
            diagnostico(metodo + ': HTTP ' + respuesta.status + ' · ' + (respuesta.type === 'opaqueredirect' ? 'redirección' : (respuesta.headers.get('content-type') || 'sin tipo de contenido')));
            let datos;
            if (respuesta.type === 'opaqueredirect') {
                datos = {error: 'El servidor redirigió la solicitud. Inicia sesión nuevamente con la misma cuenta.', estado: 'autenticacion'};
            } else if (!(respuesta.headers.get('content-type') || '').includes('application/json')) {
                datos = {error: `HTTP ${respuesta.status}: el servidor no devolvió JSON. ` +
                    (respuesta.status === 403 ? 'Rechazo de sesión, CSRF o permisos; vuelve a iniciar sesión.' : 'No existe confirmación; el pendiente se conserva.'),
                    estado: respuesta.status === 403 || respuesta.status === 401 ? 'autenticacion' : 'pendiente'};
            } else {
                try {
                    datos = await respuesta.json();
                    if (!datos || typeof datos !== 'object' || Array.isArray(datos)) throw new Error('Formato inválido');
                }
                catch (error) { datos = {error: `HTTP ${respuesta.status}: JSON ilegible. No se confirmó la entrega.`, estado: 'pendiente'}; }
            }
            return {respuesta, datos};
        } catch (original) {
            const error = new Error(original.name === 'AbortError' ? 'El servidor no respondió en 15 segundos. Pendiente conservado.' : 'No se pudo contactar al servidor. Pendiente conservado.');
            error.estado = 'pendiente'; error.red = true;
            diagnostico(error.message); throw error;
        } finally { clearTimeout(tiempo); }
    }
    function errorHTTP(respuesta, datos) {
        const error = new Error((respuesta.status ? `HTTP ${respuesta.status}: ` : '') + (datos.error || 'No hay confirmación válida del UUID.') +
            (datos.referencia ? ' Referencia: ' + datos.referencia : ''));
        error.http = respuesta.status;
        error.estado = datos.estado || ([401, 403].includes(respuesta.status) ? 'autenticacion' : [400, 409].includes(respuesta.status) ? 'rechazado' : 'pendiente');
        error.revision = datos.anterior ? {anterior: datos.anterior, actual: datos.actual} : null;
        error.usuario = datos.error_usuario;
        error.codigo = datos.codigo; error.fase = datos.fase;
        error.campos = Array.isArray(datos.campos) ? datos.campos : [];
        error.guardado = datos.guardado;
        error.espera = Number(datos.espera_segundos) || 0;
        return error;
    }
    function mostrarRechazo(error, qr) {
        const simple = error.usuario || (/^Espera \d|^Cada entrega|^Prepara|^La jornada|^Este trabajador/.test(error.message) ? error.message :
            error.estado === 'autenticacion' ? 'Inicia sesión de nuevo con tu cuenta de planillera. La entrega se conserva.' :
            'No se pudo confirmar la entrega. Conserva el formulario y reintenta la misma operación.');
        if (qr && error.espera > 0) esperasServidor.set(qr, Date.now() + error.espera * 1000);
        const caja = document.getElementById('errorRegistroCosecha');
        if (caja) {
            caja.hidden = false;
            document.getElementById('explicacionRegistroCosecha').textContent = simple;
            const etiquetas = {trabajador: 'trabajador', trabajador_qr: 'QR', cantidad: 'cantidad', entrega_uuid: 'identificador de entrega'};
            const campos = (error.campos || []).map(c => etiquetas[c]).filter(Boolean);
            document.getElementById('detalleSeguroRegistro').textContent =
                (error.fase === 'cliente' ? 'La entrega fue rechazada en el dispositivo antes de enviarse.' : error.fase === 'formulario' ? 'Django rechazó los datos del formulario.' : error.fase === 'registro' ? 'El servicio rechazó la entrega.' : error.fase === 'sincronizacion' ? 'El servidor rechazó la sincronización; el pendiente se conserva.' : 'No se recibió una confirmación válida.') +
                (campos.length ? ' Revisa: ' + campos.join(', ') + '.' : '') +
                (error.guardado === false ? ' Este intento no creó una cosecha nueva.' : ' Reintenta la misma entrega; no crees otra para sustituirla.');
        }
        avisar(error.message, 'error', simple);
    }
    function comprobarPantalla() {
        if (!window.PlazoAgro?.vigente() || document.documentElement.classList.contains('sesion-verificando')) {
            throw new Error('Comprueba tu sesión antes de continuar. Tus pendientes se conservan.');
        }
    }
    // Compartir solo la lectura en vuelo. Cada operación conserva la validación del servidor.
    let consultaSesion;
    function comprobarSesion() {
        if (!consultaSesion) consultaSesion = leerSesion().finally(() => { consultaSesion = null; });
        return consultaSesion;
    }
    async function leerSesion() {
        comprobarPantalla();
        diagnostico('Comprobando sesión de Planillera/o, propietario y CSRF actualizado.');
        const resultado = await peticion(ui.dataset.estado);
        comprobarPantalla();
        if (!resultado.respuesta.ok || !resultado.datos.propietario || !resultado.datos.csrf) {
            csrf = null;
            if ([401, 403].includes(resultado.respuesta.status)) await volverAlLogin();
            throw errorHTTP(resultado.respuesta, {...resultado.datos, error: resultado.datos.error || 'El servidor no entregó propietario y CSRF válidos. No se enviaron entregas.'});
        }
        try { sessionStorage.removeItem('agrokodit-login-jornada'); } catch (error) {}
        fechaServidor = resultado.datos.fecha_operativa;
        if (fechaServidor && fechaServidor !== diaPantalla) revisarDia();
        desconectada = false; csrf = resultado.datos.csrf;
        if (typeof resultado.datos.trazabilidad_activa === 'boolean') diagnostico('Trazabilidad informada por el servidor: ' + (resultado.datos.trazabilidad_activa ? 'ACTIVA' : 'APAGADA'));
        comprobarPantalla();
        if (propietario && propietario !== resultado.datos.propietario) {
            PlazoAgro.bloquear('La cuenta cambió', false);
            throw new Error('La cuenta cambió. Tus pendientes se conservan.');
        }
        if (propietario !== resultado.datos.propietario) {
            propietario = resultado.datos.propietario;
            paquete = await leer('jornadas', propietario) || null;
            await guardar('meta', propietario, 'activa'); catalogo();
        }
        document.dispatchEvent(new Event('agro-servidor-disponible'));
        return resultado.datos;
    }
    async function revisarSesionRechazada(error) {
        if (error.estado !== 'autenticacion') return;
        // Un 403 de CSRF no equivale a sesión vencida: consultar antes de redirigir.
        try { await comprobarSesion(); } catch (fallo) { diagnostico(fallo.message); }
    }
    async function enviar(entrega) {
        comprobarPantalla();
        const {respuesta, datos} = await peticion(ui.dataset.sincronizar, {
            method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrf},
            body: JSON.stringify({...(entrega.tipo === 'bin' ? {tipo:'bin', cuadrilla:entrega.cuadrilla} : {}), firma: entrega.firma, uuid: entrega.uuid, qr: entrega.qr, cantidad: cantidadEntrega(entrega), fecha: entrega.fecha}),
        });
        if (!respuesta.ok || datos.confirmado !== entrega.uuid) throw errorHTTP(respuesta, datos);
        diagnostico('HTTP ' + respuesta.status + ': UUID confirmado por Django.');
        return datos;
    }
    async function actualizarUltima(entrega) {
        if (!paquete) return;
        const trabajador = paquete.jornada.trabajadores.find(t => t.qr === entrega.qr);
        if (trabajador && (!trabajador.ultima || Date.parse(entrega.fecha) > Date.parse(trabajador.ultima))) trabajador.ultima = entrega.fecha;
        await guardar('jornadas', paquete);
    }
    async function registrarOnline(datos) {
        const qr = datos && datos.qr_uuid;
        if (!qr || operacionesEnCurso.has(qr) || (bloqueos.get(qr) || 0) > Date.now()) return;
        const clave = claveOperacion(qr), cuerpo = new FormData(formulario);
        cuerpo.set('entrega_uuid', clave); cuerpo.set('trabajador_qr', qr);
        const cuenta = document.body.dataset.qrPropio;
        const ficha = {qr, uuid: clave, dia: diaSeleccion, cantidad: cuerpo.get('cantidad'), estado: 'incierto'};
        const previo = borradores.get(qr);
        let enviado = false;
        operacionesEnCurso.add(qr); capturando = true;
        bloqueos.set(qr, Date.now() + 5000);
        const boton = document.getElementById('botonRegistrarCosecha'); boton.disabled = true;
        document.dispatchEvent(new CustomEvent('cosecha-registrando'));
        document.getElementById('errorRegistroCosecha').hidden = true;
        document.getElementById('mensajeQR').textContent = '';
        try {
            const cuentaEsperada = document.body.dataset.qrPropio;
            await comprobarSesion();
            if (cuentaEsperada && propietario !== cuentaEsperada) {
                const error = new Error('La sesión cambió. Inicia sesión con la cuenta que preparó esta pantalla.');
                error.estado = 'autenticacion'; throw error;
            }
            if (!revisarDia()) throw Error('La jornada cambió. Revisa la operación.');
            // Solo el POST directo necesita esta protección. La cola ya guarda sus UUID.
            await persistirBorrador(cuenta, ficha);
            borradores.set(qr, ficha);
            reintentosOnline.set(qr, clave);
            enviado = true;
            cuerpo.set('csrfmiddlewaretoken', csrf);
            const {respuesta, datos: resultado} = await peticion(formulario.action, {
                method: 'POST', headers: {'X-Requested-With': 'XMLHttpRequest', 'X-CSRFToken': csrf}, body: cuerpo,
            });
            if (!respuesta.ok || resultado.confirmado !== clave) throw errorHTTP(respuesta, resultado);
            await retirarConfirmado(cuenta, ficha);
            if (Number.isFinite(Date.parse(resultado.fecha))) ultimasLocales.set(qr, Date.parse(resultado.fecha));
            if ((datosOnline[selector.value] || {}).qr_uuid === qr) {
                document.getElementById('id_entrega_uuid').value = uuid();
                selector.value = ''; selector.dispatchEvent(new Event('change'));
            }
            avisar(resultado.mensaje || 'Entrega registrada.', 'exito', null, clave);
            document.dispatchEvent(new Event('agro-servidor-disponible'));
            document.dispatchEvent(new CustomEvent('cosecha-confirmada'));
            document.dispatchEvent(new CustomEvent('cosecha-lista-siguiente'));
        } catch (error) {
            diagnostico(error.message);
            if (enviado && (previo?.estado === 'incierto' ||
                (error.guardado !== false && error.estado !== 'autenticacion'))) {
                reintentosInciertos.add(qr);
            } else if (enviado) {
                ficha.estado = 'editado';
                reintentosOnline.delete(qr);
                await persistirBorrador(cuenta, ficha).catch(fallo => diagnostico(fallo.message));
            }
            mostrarRechazo(error, qr);
            await revisarSesionRechazada(error);
            document.dispatchEvent(new CustomEvent('cosecha-rechazada'));
        } finally {
            operacionesEnCurso.delete(qr); capturando = operacionesEnCurso.size > 0; boton.disabled = true;
        }
    }
    async function finalizarConfirmada(entrega) {
        // Solo se entra con acuse HTTP válido o con su copia local del mismo UUID.
        acusesMemoria.add(entrega.uuid);
        try {
            await transaccion('pendientes', 'readwrite', s => {
                const r = s.get(entrega.uuid);
                r.onsuccess = () => { if (r.result) s.put({...r.result, acuse_uuid: entrega.uuid, estado: 'confirmado', error: ''}); };
            });
            notificarCola();
        } catch (error) { diagnostico('Acuse recibido; no se pudo guardar su copia local: ' + error.message); }
        // Una actualización de catálogo no condiciona el acuse de la cosecha.
        try { if (entrega.tipo !== 'bin') await actualizarUltima(entrega); }
        catch (error) { diagnostico('Entrega confirmada; actualización secundaria fallida (jornada): ' + error.message); }
        try {
            if (entrega.tipo !== 'bin') await retirarConfirmado(entrega.propietario, entrega);
            await transaccion('pendientes', 'readwrite', s => s.delete(entrega.uuid));
            acusesMemoria.delete(entrega.uuid); notificarCola();
            return true;
        } catch (error) {
            diagnostico('Cosecha confirmada; limpieza local pendiente: ' + error.message);
            return false;
        }
    }
    function cancelarReintento() {
        clearTimeout(temporizadorReintento); temporizadorReintento = null;
    }
    function programarReintento() {
        if (temporizadorReintento || !navigator.onLine) return;
        const demora = [3000, 10000, 30000, 60000][Math.min(numeroReintento++, 3)];
        diagnostico('Conexión temporalmente fallida; se revisará la cola antes de reintentar en ' + demora / 1000 + ' s.');
        temporizadorReintento = setTimeout(() => { temporizadorReintento = null; automatico(); }, demora);
    }
    function notificarResumen() {
        resumenPendiente = false;
        ultimoResumen = Date.now();
        document.dispatchEvent(new CustomEvent('cosecha-confirmada'));
    }
    function confirmado(entrega) {
        if (entrega.tipo === 'bin') document.dispatchEvent(new CustomEvent('bin-confirmado',{detail:entrega.uuid}));
        document.dispatchEvent(new Event('agro-servidor-disponible'));
        // Los paneles visibles consultan el servidor al recibir este evento.
        if (sincronizando && Date.now() - ultimoResumen < 2000) resumenPendiente = true;
        else notificarResumen();
        const lista = document.getElementById('confirmacionesEntregas');
        if (lista) {
            const item = document.createElement('li'); item.className = 'list-group-item list-group-item-success small';
            item.textContent = `Confirmado: ${nombreEntrega(entrega)} · ${fechaChile(entrega.fecha)} · ${cantidadEntrega(entrega)} ${entrega.tipo === 'bin' ? 'bin' : 'capacho'}`;
            lista.prepend(item); while (lista.children.length > 3) lista.lastElementChild.remove();
        }
    }
    async function conservarError(entrega, error) {
        entrega.estado = error.estado || 'pendiente'; entrega.error = error.message; entrega.http = error.http || 0;
        if (error.revision) entrega.revision = error.revision;
        await transaccion('pendientes', 'readwrite', s => {
            const solicitud = s.get(entrega.uuid);
            solicitud.onsuccess = () => {
                // No resucitar una fila confirmada por otra pestaña ni modificar su carga original.
                if (solicitud.result) s.put({...solicitud.result, estado: entrega.estado, error: entrega.error, http: entrega.http,
                    ...(error.revision ? {revision: error.revision} : {})});
            };
        });
    }
    function mensajeWorker(worker, tipo, espera = 45000) {
        return new Promise((resolve, reject) => {
            const canal = new MessageChannel();
            const tiempo = setTimeout(() => { canal.port1.close(); reject(new Error('No se confirmó la preparación de recursos. Reintenta con conexión.')); }, espera);
            canal.port1.onmessage = evento => { clearTimeout(tiempo); canal.port1.close(); resolve(evento.data); };
            try { worker.postMessage({type: tipo}, [canal.port2]); }
            catch (error) { clearTimeout(tiempo); canal.port1.close(); reject(error); }
        });
    }
    async function prepararPublica(soloVerificar = false) {
        if (!window.isSecureContext || !navigator.serviceWorker) throw new Error('Se necesita HTTPS y un navegador compatible.');
        const registro = await Promise.race([navigator.serviceWorker.ready, new Promise((_, reject) => setTimeout(() => reject(new Error('La PWA aún no está lista. Recarga con internet y vuelve a preparar.')), 15000))]);
        // navigator.onLine puede seguir siendo true sin salida real a Internet.
        // Una instalación ya preparada se comprueba localmente antes de pedir red.
        if (navigator.serviceWorker.controller) {
            const guardada = await mensajeWorker(navigator.serviceWorker.controller, 'VERIFICAR_PUBLICA', 2000).catch(() => null);
            if (guardada?.ok && guardada.protocolo === 2 && guardada.verificado === true) {
                const inicio = await mensajeWorker(navigator.serviceWorker.controller, 'PREFERIR_PLANILLERA');
                if (!inicio.ok) throw new Error('No se confirmó el inicio sin conexión.');
                controladorVerificado = navigator.serviceWorker.controller;
                return;
            }
        }
        if (!soloVerificar && !workerRevisado) {
            await registro.update(); workerRevisado = true;
            if (registro.installing) await new Promise((resolve, reject) => {
                const instalando = registro.installing;
                const tiempo = setTimeout(() => { instalando.removeEventListener('statechange', revisar); reject(new Error('La actualización aún no terminó. Reintenta con conexión.')); }, 15000);
                function revisar() {
                    if (!['installed', 'activated', 'redundant'].includes(instalando.state)) return;
                    clearTimeout(tiempo); instalando.removeEventListener('statechange', revisar);
                    instalando.state === 'redundant' ? reject(new Error('No se pudo actualizar el modo sin conexión.')) : resolve();
                }
                instalando.addEventListener('statechange', revisar); revisar();
            });
        }
        const worker = (!soloVerificar && registro.waiting) || navigator.serviceWorker.controller || registro.active;
        const resultado = await mensajeWorker(worker, soloVerificar ? 'VERIFICAR_PUBLICA' : 'PREPARAR_PUBLICA');
        if (!resultado.ok || resultado.protocolo !== 2 || resultado.verificado !== true) throw new Error('No se completó la preparación. Conéctate y reintenta; tus pendientes se conservan.');
        if (registro.waiting === worker || !navigator.serviceWorker.controller) {
            await new Promise((resolve, reject) => {
                const tiempo = setTimeout(() => { navigator.serviceWorker.removeEventListener('controllerchange', revisar); reject(new Error('Esta pantalla aún no está controlada por la PWA. Reintenta con conexión.')); }, 15000);
                function revisar() {
                    if (!navigator.serviceWorker.controller || (registro.waiting === worker)) return;
                    clearTimeout(tiempo); navigator.serviceWorker.removeEventListener('controllerchange', revisar); resolve();
                }
                navigator.serviceWorker.addEventListener('controllerchange', revisar);
                if (registro.waiting === worker) worker.postMessage({type: 'ACTUALIZAR_AGROKODIT'});
                revisar();
            });
        }
        const control = navigator.serviceWorker.controller;
        const comprobacion = await mensajeWorker(control, 'VERIFICAR_PUBLICA');
        if (!comprobacion.ok || comprobacion.protocolo !== 2 || !comprobacion.verificado) throw new Error('Faltan recursos del modo sin conexión. Reintenta con conexión.');
        if (!(await mensajeWorker(control, 'PREFERIR_PLANILLERA')).ok) throw new Error('No se confirmó el inicio sin conexión.');
        controladorVerificado = control;
    }
    async function asegurarRecursos(soloVerificar = !navigator.onLine, forzar = false) {
        if (tareaRecursos) return tareaRecursos;
        if (recursosListos && controladorVerificado === navigator.serviceWorker?.controller && !forzar) return true;
        recursosListos = false;
        const tarea = prepararPublica(soloVerificar).then(() => {
            recursosListos = true; return true;
        }).catch(error => {
            falloPreparacion = true; diagnostico('Preparación de pantalla: ' + error.message); return false;
        }).finally(async () => { tareaRecursos = null; await estadoUI(); });
        tareaRecursos = tarea;
        await estadoUI();
        return tarea;
    }
    function avisarActualizacionFallida(error) {
        // La actualización automática tiene indicador propio. No sustituir un acuse.
        falloPreparacion = true;
        diagnostico(error.message);
    }
    async function preparar(soloAsignaciones = false, condicional = false) {
        if (preparando) return;
        preparando = true;
        falloPreparacion = false;
        try {
            if (!condicional) { avisar('Preparando pantalla y datos mínimos…'); await estadoUI(); }
            await comprobarSesion();
            if (!await asegurarRecursos(false)) throw new Error('No se pudo preparar el modo sin conexión. Reintenta con conexión; tus pendientes se conservan.');
            if (condicional && (capturando || sincronizando || selector.value)) {
                revisionPendiente = true;
                return;
            }
            const {respuesta, datos} = await peticion(ui.dataset.preparar, {method: 'POST', headers: {'X-CSRFToken': csrf},
                body: new URLSearchParams(condicional && vigente() ? {firma: paquete.firma} : {})});
            if (!respuesta.ok) {
                if (respuesta.status === 401) await volverAlLogin();
                throw new Error(datos.error || 'No se pudo preparar la jornada.');
            }
            if (datos.sin_cambios === true) {
                if (!paquete || datos.propietario !== propietario || datos.hasta !== paquete.jornada.hasta) throw new Error('No se pudo comprobar la jornada guardada.');
                diagnostico('Asignaciones y autorización comprobadas: sin cambios, sin descargar otro catálogo.');
                return;
            }
            if (condicional && (capturando || sincronizando || selector.value)) {
                // Si se comenzó una entrega durante la consulta, revisar otra vez al terminar.
                revisionPendiente = true;
                return;
            }
            comprobarPantalla();
            if (datos.jornada.propietario !== propietario) throw new Error('Revisa tu cuenta.');
            datos.marca = PlazoAgro.marca;
            await guardar('jornadas', datos); paquete = datos;
            ultimaActualizacion = Date.now(); revisionPendiente = false;
            await guardar('meta', propietario, 'activa');
            if (navigator.storage && navigator.storage.persist) await navigator.storage.persist();
            catalogo();
            if (!condicional) avisar(`Jornada preparada: ${datos.jornada.trabajadores.length} trabajadores disponibles offline. Los registros pendientes anteriores se conservan.`);
        } catch (error) {
            avisarActualizacionFallida(error);
            if (!condicional) avisar(error.message);
        }
        finally { preparando = false; await estadoUI(); setTimeout(() => actualizarDatosAutomatica(false), 0); }
    }
    async function actualizarDatosAutomatica(solicitar = true) {
        if (actualizando) return actualizando;
        if (solicitar) revisionPendiente = true;
        if (!revisionPendiente || !navigator.onLine || capturando || sincronizando || preparando || selector?.value) return;
        const demora = 60000 - (Date.now() - ultimaActualizacion);
        if (demora > 0) {
            if (!revisionProgramada) revisionProgramada = setTimeout(() => {
                revisionProgramada = null; actualizarDatosAutomatica(false);
            }, demora);
            return;
        }
        clearTimeout(revisionProgramada); revisionProgramada = null; revisionPendiente = false;
        actualizando = (async () => {
            await inicializada;
            // Limitar también los intentos fallidos al volver varias veces a la PWA.
            ultimaActualizacion = Date.now();
            if (capturando || sincronizando || preparando || selector.value) { revisionPendiente = true; return; }
            // Toda Planillera autenticada prepara su jornada, conservando el límite
            // absoluto del servidor; esto no amplía ni sustituye la sesión Django.
            await preparar(true, true);
        })().catch(avisarActualizacionFallida).finally(() => { actualizando = null; });
        return actualizando;
    }
    function claveCierre(propietaria, cuadrilla, fecha) { return 'cierre:' + propietaria + ':' + cuadrilla + ':' + fecha; }
    function fechaClaveChile(valor) {
        const partes = new Intl.DateTimeFormat('en-CA', {timeZone: 'America/Santiago', calendar: 'gregory',
            numberingSystem: 'latn', year: 'numeric', month: '2-digit', day: '2-digit'}).formatToParts(new Date(valor));
        const campos = Object.fromEntries(partes.map(parte => [parte.type, parte.value]));
        return [campos.year, campos.month, campos.day].join('-');
    }
    async function encolar(entrega, contexto, soloValidar = false) {
        if (ui.dataset.reportes !== 'si') return guardarEnCola(entrega, contexto, soloValidar);
        const operacion = async () => {
            const item = contexto.jornada.trabajadores.find(t => t.qr === entrega.qr);
            const fecha = fechaClaveChile(entrega.fecha);
            const grupo = entrega.tipo === 'bin' ? entrega.cuadrilla : item?.cuadrilla;
            if (grupo && await leer('meta', claveCierre(entrega.propietario, grupo, fecha))) {
                throw Object.assign(new Error('La jornada de esta cuadrilla ya está cerrada. No se creó otra entrega.'), {fase: 'cliente', guardado: false});
            }
            return guardarEnCola(entrega, contexto, soloValidar);
        };
        return navigator.locks ? navigator.locks.request('agrokodit-captura-cierre', {mode: 'shared'}, operacion) : operacion();
    }
    async function guardarPendiente(entrega, contexto) {
        await encolar(entrega, contexto);
        if (sincronizando) capturaEnEspera = true;
    }
    async function guardarEnCola(entrega, contexto, soloValidar = false) {
        if (entrega.tipo === 'bin') {
            if (contexto !== paquete || !gruposBin().some(g => g.id === entrega.cuadrilla))
                throw Error('Actualiza la autorización de bines con conexión.');
            return transaccion('pendientes','readwrite', s => s.add(entrega));
        }
        const intervalo = Math.max(60, contexto.jornada.intervalo) * 1000;
        const item = contexto.jornada.trabajadores.find(t => t.qr === entrega.qr);
        if (!vigente(contexto) || !autorizadoLocal(item, contexto)) throw Object.assign(new Error('Este trabajador no está autorizado para esta jornada. Actualiza los datos con conexión; tus pendientes se conservan.'), {fase: 'cliente', guardado: false});
        return transaccion('pendientes', 'readwrite', (s, fin, abortar) => {
            const consulta = s.getAll();
            consulta.onsuccess = () => {
                const cercanos = consulta.result.filter(p => p.qr === entrega.qr);
                const tiempos = cercanos.map(p => Date.parse(p.fecha));
                if (ultimasLocales.get(entrega.qr) !== Date.parse(entrega.fecha) && ultimasLocales.has(entrega.qr)) tiempos.push(ultimasLocales.get(entrega.qr));
                if (item.ultima) tiempos.push(Date.parse(item.ultima));
                if (intervalo && tiempos.some(t => Math.abs(Date.parse(entrega.fecha) - t) < intervalo)) {
                    const texto = `Espera ${Math.ceil((Math.max(...tiempos) + intervalo - Date.parse(entrega.fecha)) / 1000)} segundos entre entregas del mismo trabajador.`;
                    abortar(Object.assign(new Error(texto), {usuario: texto, fase: 'cliente', guardado: false, codigo: 'cooldown'})); return;
                }
                if (!soloValidar) s.add(entrega); fin(entrega);
            };
        });
    }
    async function automatico() {
        if (sincronizando || capturando || preparando) return;
        try {
            await inicializada;
            const propias = (await todos()).filter(p => p.propietario === propietario);
            if (!propias.length) { cancelarReintento(); await estadoUI(); return; }
            const antiguos = propias.filter(p => !tieneAcuse(p) && !p.nombre);
            if (antiguos.length) {
                avisar(`Se conservan ${antiguos.length} pendientes antiguos. Guarda un respaldo y pulsa Sincronizar pendientes; no se enviarán automáticamente.`);
                diagnostico('Pendientes antiguos detectados: revisión y sincronización manual, sin migración de datos.'); return;
            }
            if (navigator.onLine || propias.every(tieneAcuse)) await sincronizar();
        } catch (error) { avisar(error.message); diagnostico(error.message); }
    }
    async function sincronizar() {
        if (sincronizando) { diagnostico('Ya hay una sincronización en curso. Consulta su última fase.'); return; }
        sincronizando = true;
        try {
            if (navigator.locks) {
                await navigator.locks.request('agrokodit-sincronizacion', {ifAvailable: true}, async lock => {
                    if (lock) await procesarCola();
                    else diagnostico('Otra ventana ya está procesando la cola; no se envían solicitudes duplicadas.');
                });
            } else await procesarCola();
        } catch (error) { avisar(error.message, 'error'); diagnostico(error.message); }
        finally {
            sincronizando = false; enCurso = null;
            document.getElementById('entregasPendientes')?.removeAttribute('aria-busy');
            if (resumenPendiente) notificarResumen();
            const continuar = capturaEnEspera && !temporizadorReintento;
            capturaEnEspera = false;
            try { await estadoUI(); } catch (error) { diagnostico('No se pudo refrescar el contador local: ' + error.message); }
            if (continuar && navigator.onLine && window.PlazoAgro?.vigente()) setTimeout(automatico, 0);
            setTimeout(() => actualizarDatosAutomatica(false), 0);
        }
    }
    async function procesarCola() {
        let pendientes = [];
        let confirmados = 0, fallidos = 0, limpiezaPendiente = 0;
        try {
            await inicializada;
            pendientes = (await todos()).filter(p => p.propietario === propietario);
            if (!pendientes.length) { cancelarReintento(); return; }
            cancelarReintento();
            for (const entrega of pendientes.filter(tieneAcuse)) {
                if (!await finalizarConfirmada(entrega)) limpiezaPendiente++;
            }
            pendientes = pendientes.filter(p => !tieneAcuse(p));
            if (!pendientes.length) {
                if (limpiezaPendiente) avisar('Confirmación recibida. Falta actualizar el almacenamiento local.', 'aviso');
                return;
            }
            document.getElementById('entregasPendientes')?.setAttribute('aria-busy', 'true');
            avisar('Sincronizando: comprobando sesión y enviando pendientes…');
            diagnostico('Sincronización solicitada con ' + pendientes.length + ' pendientes reales de envío.');
            document.getElementById('sincronizarEntregas').disabled = true;
            await comprobarSesion();
            // La misma lectura ordenada alimenta la lista y este recorrido, tras validar la cuenta.
            pendientes = (await todos()).filter(p => p.propietario === propietario);
            mostrarCola(pendientes);
            pendientes = pendientes.filter(p => !tieneAcuse(p));
            diagnostico('Sesión y propietario comprobados; pendientes de esta cuenta: ' + pendientes.length + '.');
            pendientes.sort((a,b) => Date.parse(a.fecha) - Date.parse(b.fecha));
            for (const entrega of pendientes) {
                enCurso = entrega.uuid;
                avisar('Sincronizando: ' + nombreEntrega(entrega) + ' · ' + fechaChile(entrega.fecha));
                const fila = filasCola.get(entrega.uuid);
                if (fila) fila.estado.textContent = 'Enviando';
                try {
                    comprobarPantalla();
                    await enviar(entrega);
                } catch (error) {
                    fallidos++;
                    await conservarError(entrega, error);
                    const visible = filasCola.get(entrega.uuid);
                    if (visible) {
                        visible.estado.textContent = 'Revisar';
                        visible.estado.dataset.estado = 'atencion';
                    }
                    diagnostico(error.message);
                    if (error.estado === 'autenticacion' || error.red || error.http >= 500) throw error;
                    continue;
                }
                // El envío ya terminó: fallos locales posteriores nunca son rechazo de Django.
                confirmados++;
                if (await finalizarConfirmada(entrega)) retirarFila(entrega.uuid);
                else {
                    limpiezaPendiente++;
                    await estadoUI();
                }
                confirmado(entrega);
            }
            numeroReintento = 0;
            if (confirmados) {
                const aviso = fallidos ? 'Sincronización parcial. Revisa las operaciones pendientes.' :
                    limpiezaPendiente ? 'Confirmación recibida. Falta actualizar el almacenamiento local.' :
                    'Sincronización completada.';
                avisar(`Confirmaciones: ${confirmados}. Pendientes de revisión: ${fallidos}.`,
                    fallidos || limpiezaPendiente ? 'aviso' : 'exito', aviso);
            }
            else if (fallidos) avisar('Hay operaciones rechazadas o sin confirmación. Revisa su estado en Pendientes.', 'error');
        } catch (error) {
            capturaEnEspera = false;
            if (error.red) { desconectada = true; conexionIncierta = true; }
            if (error.estado === 'autenticacion') {
                for (const entrega of pendientes) if (await leer('pendientes', entrega.uuid)) await conservarError(entrega, error);
            }
            if (confirmados) avisar(`Confirmaciones: ${confirmados}. Otras operaciones siguen pendientes.`, 'aviso', 'Sincronización parcial. Revisa las operaciones pendientes.');
            else avisar(error.message + ' Los registros sin confirmación siguen guardados.', 'error');
            diagnostico(error.message);
            await revisarSesionRechazada(error);
            if (error.red || error.http >= 500) programarReintento();
        }
    }
    function gruposBin() {
        if (!propietario || !vigente() || !autorizacionesActuales() || !paquete.firma ||
            !Array.isArray(paquete.jornada.cuadrillas) || (document.body.dataset.qrPropio && document.body.dataset.qrPropio !== propietario) ||
            paquete.jornada.propietario !== propietario || paquete.jornada.fecha_operativa !== hoyChile() ||
            !(Date.now() >= Date.parse(paquete.jornada.desde))) return [];
        return paquete.jornada.cuadrillas.filter(g => g.control_bin && !g.cerrada);
    }
    async function capturarBin(grupo, clave) {
        await inicializada;
        const contexto = paquete;
        if (!gruposBin().includes(grupo)) throw Error('La jornada cambió. Actualiza y revisa la cuadrilla.');
        const bin = {tipo:'bin', propietario, uuid:clave, firma:contexto.firma, cantidad:1,
            cuadrilla:grupo.id, nombre:grupo.nombre, fecha:new Date().toISOString(), estado:'pendiente'};
        await guardarPendiente(bin, contexto);
        notificarCola();
        estadoUI().catch(() => diagnostico('Bin guardado. Revisa el contador de pendientes.'));
        if (navigator.onLine && !sincronizando) sincronizar();
    }
    window.AgroJornada = {sinAsignacion, hayBorrador: qr => borradores.has(qr) || operacionesEnCurso.has(qr), usarCatalogo, identificar, buscar, gruposBin, capturarBin};
    document.addEventListener('DOMContentLoaded', () => {
        if (!window.PlazoAgro?.vigente()) return;
        document.addEventListener('agro-bloqueo', () => {
            Promise.resolve(conservacion).then(conservarEdicion).catch(() => window.AgroSesion?.errorConservacion());
        });
        ui = document.getElementById('jornadaOffline'); if (!ui) return;
        if (!document.getElementById('diagnosticoSincronizacion')) {
            const lista = document.createElement('ol'); lista.id = 'diagnosticoSincronizacion'; lista.className = 'small mt-2'; ui.append(lista);
        }
        formulario = document.getElementById('formRegistroCosecha'); selector = document.getElementById('id_trabajador');
        mensaje = document.getElementById('mensajeOffline'); publica = ui.dataset.publica === 'si';
        opcionesOnline = Array.from(selector.options).map(o => o.cloneNode(true));
        datosOnline = JSON.parse(document.getElementById('datosTrabajadoresCosecha').textContent);
        document.addEventListener('trabajador-identificado', evento => {
            diaSeleccion = hoyChile();
            datosOnline[evento.detail.trabajador] = evento.detail;
            const borrador = borradores.get(evento.detail.qr_uuid);
            if (borrador) {
                document.getElementById('id_entrega_uuid').value = borrador.uuid;
                if (borrador.cantidad != null) document.getElementById('id_cantidad').value = borrador.cantidad;
            }
        });
        selector.addEventListener('change', () => {
            const datos = datosOnline[selector.value];
            const borrador = datos && borradores.get(datos.qr_uuid);
            if (borrador) {
                document.getElementById('id_entrega_uuid').value = borrador.uuid;
                if (borrador.cantidad != null) document.getElementById('id_cantidad').value = borrador.cantidad;
            }
            if (!selector.value) setTimeout(() => actualizarDatosAutomatica(false), 0);
        });
        inicializada = (async () => {
            diagnostico('Interfaz v18. Abriendo IndexedDB v1 sin migrar ni borrar datos.');
            diagnostico('Origen de la PWA: ' + location.origin + '. Cambiar de dominio no traslada los pendientes ni la sesión.');
            propietario = document.body.dataset.qrPropio || await leer('meta', 'activa');
            paquete = propietario ? await leer('jornadas', propietario) || null : null;
            if (!vigente()) paquete = null;
            if (publica && !paquete) {
                propietario = null;
                PlazoAgro.bloquear('Actualiza la jornada con conexión', false);
                return;
            }
            const cuenta = document.body.dataset.qrPropio;
            if (cuenta) {
                const pendientes = await todos();
                for (const borrador of await leer('meta', 'borradores:' + cuenta) || []) {
                    const {qr, uuid: clave, estado} = borrador;
                    if (pendientes.some(p => p.propietario === cuenta && p.uuid === clave && p.qr === qr)) continue;
                    // Una ficha heredada sin marca de envío no acredita ni descarta un envío.
                    borradores.set(qr, borrador);
                    propietariosUUID.set(clave, qr);
                    if (estado !== 'editado') reintentosOnline.set(qr, clave);
                    if (estado === 'incierto') reintentosInciertos.add(qr);
                }
            }
            catalogo(); await estadoUI();
        })();
        vigilarDia();
        inicializada.then(async () => {
            if (cambioEnCurso || !PlazoAgro.vigente()) return;
            if (!navigator.onLine) { await asegurarRecursos(true); await automatico(); return; }
            try { await Promise.all([asegurarRecursos(false), actualizarDatosAutomatica()]); await automatico(); }
            catch (error) {
                diagnostico(error.message);
                if ((await todos()).some(p => p.propietario === propietario && !tieneAcuse(p))) {
                    avisar(error.message, 'error');
                    if (error.red || error.http >= 500) programarReintento();
                }
            }
        }).catch(error => {
            falloPreparacion = true; avisar(error.message); diagnostico(error.message);
        }).finally(() => { iniciando = false; estadoUI().catch(error => diagnostico(error.message)); });
        document.getElementById('prepararJornada').addEventListener('click', preparar);
        document.getElementById('reintentarModoOffline')?.addEventListener('click', () => { workerRevisado = false; preparar(); });
        document.getElementById('sincronizarEntregas').addEventListener('click', sincronizar);
        const respaldar = document.getElementById('respaldarPendientes');
        if (respaldar) respaldar.addEventListener('click', async () => {
            try {
                await inicializada;
                const pendientes = (await todos()).filter(p => p.propietario === propietario);
                const url = URL.createObjectURL(new Blob([JSON.stringify({version: 1, pendientes}, (k, v) => ['tarifa','tarifa_bin'].includes(k) ? undefined : v, 2)], {type: 'application/json'}));
                const enlace = document.createElement('a'); enlace.href = url; enlace.download = 'agrokodit-pendientes-' + new Date().toISOString().slice(0, 10) + '.json';
                enlace.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
                avisar('Respaldo descargado sin modificar IndexedDB. Consérvalo privado; no contiene contraseñas ni cookies.');
            } catch (error) { avisar(error.message); }
        });
        // La misma comprobación sirve al enviar y al agotar la espera.
        async function validarSeleccion(qr) {
            if (diaSeleccion !== hoyChile()) return false;
            const datos = await window.AgroJornada.validarFicha(qr);
            if (!datos || diaSeleccion !== hoyChile() || !selector.value ||
                document.getElementById('id_trabajador_qr').value !== qr) return false;
            const ultima = Date.parse(datos.ultima);
            if (ultima && !reintentosInciertos.has(qr) &&
                ultima + Number(formulario.dataset.intervalo) * 1000 > Date.now()) {
                ultimasLocales.set(qr, Math.max(ultima, ultimasLocales.get(qr) || 0));
                document.getElementById('botonRegistrarCosecha').disabled = true;
                return false;
            }
            return true;
        }
        let validando = false;
        formulario.addEventListener('submit', async evento => {
            evento.preventDefault(); evento.stopImmediatePropagation();
            const botonActual = document.getElementById('botonRegistrarCosecha');
            if (validando || !selector.value || botonActual.disabled) return;
            const identidad = document.getElementById('id_trabajador_qr').value;
            const instante = new Date().toISOString();
            validando = true;
            botonActual.setAttribute('aria-busy', 'true');
            botonActual.classList.add('en-proceso');
            try {
                if (!await validarSeleccion(identidad) || botonActual.disabled) return;
            } finally {
                validando = false;
                botonActual.removeAttribute('aria-busy');
                botonActual.classList.remove('en-proceso');
            }
            const captura = instante;
            const anterior = borradores.get(datosOnline[selector.value]?.qr_uuid || selector.value);
            if (anterior && !anterior.estado && !window.confirm(
                'Hay un borrador antiguo sin prueba de envío. Revisa Registros antes de continuar. ¿Registrar con su UUID si aún no existe?')) return;
            if (anterior?.dia && anterior.dia !== hoyChile() &&
                !window.confirm('El borrador es de otro día. Revisa antes de continuar. ¿Confirmas registrar hoy solo si esa entrega aún no existe?')) {
                evento.preventDefault(); evento.stopImmediatePropagation(); return;
            }
            const contexto = paquete; // Mantener la cuenta de captura aunque otra pestaña cambie de sesión.
            const datos = usarCatalogo() ? {qr_uuid: selector.value} : datosOnline[selector.value];
            const item = contexto && contexto.jornada.trabajadores.find(t => datos && t.qr === datos.qr_uuid);
            // Las otras unidades siguen usando el formulario y servicio existentes, sin recarga.
            if (reintentosOnline.has(identidad)) {
                if (usarCatalogo()) { avisar('Conéctate para verificar la entrega anterior.', 'aviso'); return; }
                if (Number(anterior.cantidad) !== Number(document.getElementById('id_cantidad').value)) {
                    avisar('Conserva la cantidad original para reintentar la entrega.', 'aviso'); return;
                }
                await registrarOnline(datos); return;
            }
            if (!usarCatalogo() && (!autorizadoLocal(item, contexto) || !vigente() || (datos.cuadrilla_id || null) !== (item.cuadrilla || null) || datos.tipo_unidad !== 'CAPACHO' || Boolean(datos.aporte) !== (item.modalidad === 'COLECTIVO_BIN'))) {
                await registrarOnline(datos); return;
            }
            if (item && operacionesEnCurso.has(item.qr)) return;
            if (item && (bloqueos.get(item.qr) || 0) > Date.now()) return;
            if (item) bloqueos.set(item.qr, Date.now() + 5000);
            const claveActual = claveOperacion(item ? item.qr : selector.value);
            if (item) operacionesEnCurso.add(item.qr);
            capturando = true;
            const boton = document.getElementById('botonRegistrarCosecha'); boton.disabled = true;
            document.dispatchEvent(new CustomEvent('cosecha-registrando'));
            document.getElementById('errorRegistroCosecha').hidden = true;
            let entrega, recibida = false, encolada = false;
            try {
                await inicializada;
                if (!vigente(contexto) || !item) throw new Error('Prepara o renueva la jornada con internet antes de registrar offline.');
                if (!autorizadoLocal(item, contexto)) throw Object.assign(new Error('Este trabajador no está autorizado para esta jornada. Actualiza los datos con conexión; tus pendientes se conservan.'), {fase: 'cliente', guardado: false});
                if (Number(document.getElementById('id_cantidad').value) !== 1) throw new Error('Cada entrega debe registrar exactamente 1 capacho.');
                const clave = claveActual;
                entrega = {uuid: clave, propietario: contexto.jornada.propietario, firma: contexto.firma, qr: item.qr, cantidad: 1,
                    fecha: captura, cuadrilla: item.cuadrilla, nombre: item.nombre || item.etiqueta,
                    predio_nombre: item.predio, cuartel_nombre: item.cuartel, huerto_nombre: item.huerto, estado: 'pendiente'};
                // Sin red, la escritura atómica valida también el intervalo local.
                // Con red se intenta Django primero; una respuesta perdida conserva el mismo UUID.
                let fallo;
                let reiniciado = false;
                const reiniciar = () => {
                    if (reiniciado) return;
                    reiniciado = true;
                    ultimasLocales.set(item.qr, Date.parse(entrega.fecha));
                    const elegida = usarCatalogo() ? selector.value : (datosOnline[selector.value] || {}).qr_uuid;
                    if (elegida === item.qr) {
                        document.getElementById('id_entrega_uuid').value = uuid();
                        selector.value = ''; selector.dispatchEvent(new Event('change'));
                    }
                    boton.disabled = true;
                };
                // Una captura firmada durante el vaciado se conserva en la misma cola.
                // No competir con el UUID en curso ni esperar al último acuse para liberar la ficha.
                if (navigator.onLine && !sincronizando) {
                    // Guardar antes de enviar permite recuperar incluso un cierre durante la petición.
                    await encolar(entrega, contexto); encolada = true;
                    reiniciar();
                    document.getElementById('mensajeQR').textContent = '';
                    try { await comprobarSesion(); await enviar(entrega); recibida = true; }
                    catch (error) { fallo = error; }
                }
                if (!recibida) {
                    if (!encolada) await guardarPendiente(entrega, contexto);
                    notificarCola();
                    reiniciar();
                    if (fallo?.red) conexionIncierta = true;
                    if (fallo) await conservarError(entrega, fallo);
                    if (fallo) await revisarSesionRechazada(fallo);
                    const rechazo = fallo && !fallo.red && fallo.http >= 400 && fallo.http < 500;
                    document.dispatchEvent(new CustomEvent(rechazo ? 'cosecha-rechazada' : 'cosecha-lista-siguiente'));
                    if (rechazo) mostrarRechazo(fallo, item.qr);
                    else {
                        const texto = fallo ? 'Entrega guardada en el dispositivo, pendiente de confirmación. No la registres otra vez.' :
                            (navigator.onLine ? 'Entrega guardada en este dispositivo, pendiente de sincronización.' :
                                'Entrega guardada sin conexión, pendiente de sincronización.');
                        avisar(texto, 'aviso', texto, entrega.uuid);
                    }
                    if (fallo && (fallo.red || fallo.http >= 500)) programarReintento();
                } else {
                    reiniciar();
                    confirmado(entrega);
                    const limpia = await finalizarConfirmada(entrega);
                    avisar(limpia ? 'Entrega confirmada por el servidor · 1 capacho.' : 'Entrega confirmada. Falta actualizar el almacenamiento local.',
                        limpia ? 'exito' : 'aviso', null, entrega.uuid);
                    document.dispatchEvent(new CustomEvent('cosecha-lista-siguiente'));
                }
                await estadoUI();
            } catch (error) {
                avisar(recibida ? 'Entrega confirmada. Falta refrescar este dispositivo; no la registres otra vez.' : error.message, recibida ? 'aviso' : 'error'); diagnostico(error.message);
                if (!recibida) mostrarRechazo(error, item && item.qr);
                if (!recibida) document.dispatchEvent(new CustomEvent('cosecha-rechazada'));
            }
            finally { if (item) operacionesEnCurso.delete(item.qr); capturando = operacionesEnCurso.size > 0; boton.disabled = true; }
        }, true);
        window.addEventListener('offline', () => {
            cancelarReintento(); clearTimeout(revisionProgramada); revisionProgramada = null;
            desconectada = true; csrf = null;
            // catalogo() retira la ficha online. Capturar antes la cantidad editable.
            conservacion = conservarEdicion();
            conservacion.catch(() => window.AgroSesion?.errorConservacion());
            catalogo(); estadoUI();
        });
        window.addEventListener('online', async () => {
            if (cambioEnCurso) return;
            if (requiereRevision) { await automatico(); return; }
            const recuperada = desconectada;
            conexionIncierta = true; actualizarConexion(recuperada);
            desconectada = false; catalogo();
            if (recuperada) { ultimaActualizacion = 0; await asegurarRecursos(false, true); await actualizarDatosAutomatica(); }
            await automatico();
        });
        document.addEventListener('agrokodit-sesion-caducada', evento => {
            evento.preventDefault();
            volverAlLogin(true, evento.detail?.destino).catch(() => window.AgroSesion?.errorConservacion());
        });
        document.addEventListener('agrokodit-sesion-confirmada', () => { if (navigator.onLine && !document.hidden) automatico(); });
        document.addEventListener('agrokodit-sesion-offline', evento => {
            const destino = new URL(ui.dataset.pantalla, location.origin).href;
            if (evento.detail?.destino !== destino) return;
            evento.preventDefault();
            volverAlLogin(true, destino).catch(() => window.AgroSesion?.errorConservacion());
        });
        window.addEventListener('pageshow', () => { estadoUI().catch(() => {}); actualizarDatosAutomatica(); });
        document.addEventListener('visibilitychange', () => { if (!document.hidden && navigator.onLine) actualizarDatosAutomatica().then(automatico); });
        document.addEventListener('cosecha-lista-siguiente', () => { if (navigator.onLine) setTimeout(() => actualizarDatosAutomatica(false).then(automatico), 0); });
        if (canalCola) {
            let refresco;
            canalCola.onmessage = () => {
                if (refresco) return;
                refresco = setTimeout(() => {
                    refresco = null;
                    inicializada.then(estadoUI).catch(error => diagnostico(error.message));
                }, 250);
            };
        }
        setInterval(() => { if (!requiereRevision && !document.hidden) revisarDia(); if (!vigente() && !selector.value) catalogo(); estadoUI().catch(() => {}); }, 30000);
        const cuenta = document.createElement('p'); cuenta.className = 'small text-warning fw-semibold'; cuenta.setAttribute('role', 'status');
        cuenta.id = 'cuentaEntrega'; (document.getElementById('resumenHuerto') || selector.parentElement).append(cuenta);
        const registro = document.getElementById('botonRegistrarCosecha');
        let turno = 0, esperando = '', revisando = false;
        async function actualizarCuenta() {
            if (revisando) return;
            const actual = ++turno;
            const qr = usarCatalogo() ? selector.value : (datosOnline[selector.value] || {}).qr_uuid;
            if (!qr || !selector.value) { cuenta.textContent = ''; registro.disabled = true; esperando = ''; return; }
            const item = paquete && paquete.jornada.trabajadores.find(t => t.qr === qr);
            const fechas = [ultimasLocales.get(qr) || 0];
            for (const fecha of [item?.ultima, datosOnline[selector.value]?.ultima]) if (fecha) fechas.push(Date.parse(fecha));
            for (const p of await todos()) if (p.propietario === propietario && p.qr === qr) fechas.push(Date.parse(p.fecha));
            if (actual !== turno || document.getElementById('id_trabajador_qr').value !== qr) return;
            const reintento = reintentosInciertos.has(qr);
            const configurado = Number(formulario.dataset.intervalo || paquete?.jornada.intervalo || 0);
            // La cola local aplica el mismo mínimo de seguridad que encolar().
            const intervalo = usarCatalogo() ? Math.max(60, paquete?.jornada.intervalo || configurado) : configurado;
            const fin = Math.max(Math.max(...fechas) + intervalo * 1000, esperasServidor.get(qr) || 0);
            const restante = reintento ? 0 : Math.max(0, fin - Date.now());
            if (restante) {
                esperando = qr;
                if (!cuenta.firstElementChild) {
                    const anillo = document.createElement('strong');
                    cuenta.replaceChildren(anillo, ' segundos para otra entrega de esta persona.');
                }
                cuenta.firstElementChild.textContent = Math.ceil(restante / 1000);
                cuenta.style.setProperty('--restante', Math.min(100, restante / (10 * (intervalo || 1))) + '%');
            } else {
                if (esperando === qr && !reintento) {
                    revisando = true;
                    try { if (!await validarSeleccion(qr) || actual !== turno) return; }
                    finally { revisando = false; }
                }
                esperando = '';
                cuenta.textContent = reintento ? 'La entrega sigue sin confirmar. Reintenta la misma operación para evitar duplicados.' : '';
                if (reintento) registro.textContent = 'Reintentar entrega';
                else if (borradores.has(qr) && !borradores.get(qr).estado) {
                    cuenta.textContent = 'Borrador anterior sin prueba de envío. Comprueba los registros antes de continuar.';
                    registro.textContent = 'Revisar borrador';
                }
            }
            registro.disabled = !selector.value || diaSeleccion !== hoyChile() ||
                (usarCatalogo() && (!vigente() || !autorizadoLocal(item))) || restante > 0 || operacionesEnCurso.has(qr) || (bloqueos.get(qr) || 0) > Date.now();
        }
        function actualizarFicha() {
            cuenta.textContent = '';
            registro.disabled = true;
            actualizarCuenta().catch(() => { cuenta.textContent = 'No se pudo comprobar la espera. Revisa la conexión.'; });
        }
        selector.addEventListener('change', actualizarFicha);
        document.addEventListener('trabajador-identificado', actualizarFicha);
        document.addEventListener('cosecha-enviada', evento => { if (evento.detail.qr) ultimasLocales.set(evento.detail.qr, evento.detail.fecha); });
        setInterval(() => actualizarCuenta().catch(() => {}), 1000);
    });
})();
