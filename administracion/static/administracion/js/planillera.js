document.addEventListener('DOMContentLoaded', function () {
    const trabajadores = JSON.parse(document.getElementById('datosTrabajadoresCosecha').textContent);
    const selector = document.getElementById('id_trabajador');
    const cantidad = document.getElementById('id_cantidad');
    const ayuda = document.getElementById('ayudaCantidadCosecha');
    const formulario = document.getElementById('formRegistroCosecha');
    const boton = document.getElementById('botonRegistrarCosecha');
    const bloqueos = new Map(), operaciones = new Map();
    const campoBusqueda = document.getElementById('buscarTrabajadorTexto');
    const botonBusqueda = document.getElementById('buscarTrabajadorBoton');
    const resultadosBusqueda = document.getElementById('resultadosBusquedaTrabajador');
    const estadoBusqueda = document.getElementById('estadoBusquedaTrabajador');
    let consultaActual = 0;
    function limpiarBusqueda() {
        consultaActual++;
        resultadosBusqueda.replaceChildren(); estadoBusqueda.textContent = '';
        botonBusqueda.disabled = false;
    }
    campoBusqueda.addEventListener('input', () => {
        window.AgroFormatoRut.busqueda(campoBusqueda);
        limpiarBusqueda();
    });
    async function buscarTrabajador() {
        const intento = ++consultaActual;
        resultadosBusqueda.replaceChildren(); estadoBusqueda.textContent = 'Buscando…';
        botonBusqueda.disabled = true;
        try {
            const resultado = await window.AgroJornada.buscar(campoBusqueda.value,
                document.getElementById('registroManualCosecha').dataset.buscar);
            if (intento !== consultaActual) return;
            estadoBusqueda.textContent = resultado.mensaje || 'Selecciona al trabajador.';
            for (const datos of resultado.trabajadores) {
                const opcion = document.createElement('button');
                opcion.type = 'button'; opcion.className = 'list-group-item list-group-item-action py-3';
                opcion.textContent = datos.nombre + ' · ' + (datos.cuadrilla_nombre || 'Sin cuadrilla') + ' · ' + datos.cuartel;
                opcion.addEventListener('click', () => {
                    campoBusqueda.value = ''; limpiarBusqueda();
                    document.dispatchEvent(new CustomEvent('trabajador-buscado', {detail: datos}));
                });
                resultadosBusqueda.append(opcion);
            }
        } catch (error) {
            if (intento === consultaActual) estadoBusqueda.textContent = error.message || 'No se pudo buscar. Revisa tu conexión e inténtalo de nuevo.';
        } finally { if (intento === consultaActual) botonBusqueda.disabled = false; }
    }
    botonBusqueda.addEventListener('click', buscarTrabajador);
    campoBusqueda.addEventListener('keydown', evento => {
        if (evento.key === 'Enter') { evento.preventDefault(); buscarTrabajador(); }
    });
    for (const evento of ['online', 'offline']) window.addEventListener(evento, limpiarBusqueda);
    document.addEventListener('catalogo-offline', () => {
        // La preparación inicial puede terminar mientras Django responde a la búsqueda.
        // No descartar esa respuesta autorizada ni dejar la búsqueda sin aviso.
        if (!botonBusqueda.disabled) limpiarBusqueda();
    });
    document.addEventListener('trabajador-identificado', () => { campoBusqueda.value = ''; limpiarBusqueda(); });
    function nuevoUUID() {
        if (crypto.randomUUID) return crypto.randomUUID();
        const bytes = crypto.getRandomValues(new Uint8Array(16)); bytes[6] = (bytes[6] & 15) | 64; bytes[8] = (bytes[8] & 63) | 128;
        const hex = Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
        return [hex.slice(0,8), hex.slice(8,12), hex.slice(12,16), hex.slice(16,20), hex.slice(20)].join('-');
    }
    function mostrarAsignacion() {
        const datos = trabajadores[selector.value];
        boton.classList.toggle('btn-success', Boolean(datos));
        boton.classList.toggle('btn-outline-success', !datos);
        const enlaceQR = document.getElementById('verQR');
        enlaceQR.hidden = !(datos && datos.qr_uuid);
        if (!enlaceQR.hidden) enlaceQR.href = '/trabajadores/qr/' + encodeURIComponent(datos.qr_uuid) + '/';
        const eraCapacho = cantidad.readOnly;
        const capacho = Boolean(datos && datos.tipo_unidad === 'CAPACHO');
        boton.textContent = capacho ? 'Registrar 1 capacho' : 'Registrar entrega';
        const campoCantidad = document.getElementById('campoCantidadCosecha');
        if (campoCantidad) campoCantidad.hidden = (!datos || capacho) && !campoCantidad.querySelector('[role="alert"]');
        cantidad.readOnly = capacho;
        cantidad.step = capacho ? '1' : 'any';
        if (capacho) cantidad.value = '1';
        else if (eraCapacho) cantidad.value = '';
        ayuda.textContent = capacho
            ? 'Una entrega = 1 capacho.'
            : datos && datos.unidad ? `Unidad: ${datos.unidad}.` : 'Usa la unidad asignada.';
        document.getElementById('resumenHuerto').hidden = !datos;
        if (!datos) return;
        const nombre = datos.nombre || selector.selectedOptions[0]?.textContent.split(' · ')[0] || '';
        document.getElementById('nombreTrabajadorEntrega').textContent = /^[\d.\-\skK]+$/.test(nombre) ? 'Trabajador seleccionado' : nombre || 'Trabajador seleccionado';
        const cuadrilla = document.getElementById('cuadrillaEntrega');
        if (cuadrilla) {
            cuadrilla.textContent = datos.cuadrilla_nombre || '';
            document.getElementById('filaCuadrillaEntrega').hidden = !datos.cuadrilla_nombre;
        }
        document.getElementById('cuartelEntrega').textContent = datos.cuartel;
        const predio = document.getElementById('predioEntrega');
        if (predio) predio.textContent = datos.predio || 'Nombre del predio no descargado.';
        document.getElementById('huertoEntrega').textContent = datos.huerto;
        document.getElementById('tarifaEntrega').textContent = datos.tarifa === null
            ? 'Asigna un cuartel antes de registrar.'
            : datos.aporte ? '1 capacho como aporte a cuadrilla. Sin pago individual adicional.' : `${datos.unidad} · $${datos.tarifa} por unidad`;
    }
    selector.addEventListener('change', function () {
        document.getElementById('id_trabajador_qr').value = '';
        boton.disabled = (bloqueos.get(selector.value) || 0) > Date.now();
        if (operaciones.size) document.getElementById('id_entrega_uuid').value = operaciones.get(selector.value) || nuevoUUID();
        mostrarAsignacion();
        if (selector.value) document.getElementById('registroManualCosecha').open = false;
    });
    document.addEventListener('trabajador-identificado', function (evento) {
        const datos = evento.detail;
        trabajadores[datos.trabajador] = datos;
        let opcion = Array.from(selector.options).find(item => item.value === datos.trabajador);
        if (!opcion) { opcion = new Option(datos.nombre, datos.trabajador); selector.add(opcion); }
        selector.value = datos.trabajador;
        boton.disabled = (bloqueos.get(selector.value) || 0) > Date.now();
        document.getElementById('id_trabajador_qr').value = datos.qr_uuid;
        document.getElementById('errorRegistroCosecha').hidden = true;
        mostrarAsignacion();
        document.getElementById('registroManualCosecha').open = false;
    });
    document.addEventListener('catalogo-offline', function (evento) {
        for (const datos of evento.detail) trabajadores[datos.trabajador] = datos;
    });
    mostrarAsignacion();
    // Opciones visuales: no intervenir en preparación, envíos ni datos locales.
    const manual = document.getElementById('registroManualCosecha');
    const movil = window.matchMedia('(max-width: 991.98px)');
    function adaptarManual() { if (!manual.querySelector('[role="alert"]')) manual.open = !movil.matches; }
    adaptarManual();
    if (movil.addEventListener) movil.addEventListener('change', adaptarManual);
    const soporte = document.getElementById('soporteJornada');
    const abrirSoporte = document.getElementById('abrirSoporteJornada');
    abrirSoporte.addEventListener('click', function () {
        soporte.hidden = !soporte.hidden;
        abrirSoporte.setAttribute('aria-expanded', String(!soporte.hidden));
    });
    formulario.addEventListener('invalid', function (evento) {
        let padre = evento.target.parentElement;
        while (padre && padre !== formulario) { if (padre.tagName === 'DETAILS') padre.open = true; padre = padre.parentElement; }
        if (evento.target.id === 'id_cantidad') document.getElementById('campoCantidadCosecha').hidden = false;
    }, true);
    formulario.addEventListener('submit', function (evento) {
        if (evento.defaultPrevented) return;
        const trabajador = selector.value;
        if ((bloqueos.get(trabajador) || 0) > Date.now()) { evento.preventDefault(); return; }
        bloqueos.set(trabajador, Date.now() + 5000);
        operaciones.set(trabajador, document.getElementById('id_entrega_uuid').value);
        boton.disabled = true;
        document.dispatchEvent(new CustomEvent('cosecha-enviada', {detail: {qr: (trabajadores[trabajador] || {}).qr_uuid, fecha: Date.now()}}));
        setTimeout(() => { if (selector.value === trabajador) boton.disabled = false; }, 5000);
    });
    window.addEventListener('pageshow', function () {
        bloqueos.clear();
        boton.disabled = false;
    });
});
