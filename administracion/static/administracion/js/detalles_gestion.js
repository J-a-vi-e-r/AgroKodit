// Un modal reutiliza el detalle ya autorizado y renderizado, también tras editar.
document.getElementById('modalDetalleCuadrilla')?.addEventListener('show.bs.modal', function (evento) {
    const boton = evento.relatedTarget;
    const contenido = boton?.closest('.cuadrilla-tarjeta')?.querySelector('.contenido-detalle-cuadrilla');
    const cuerpo = this.querySelector('.modal-body');
    this.querySelector('.modal-title').textContent = boton?.dataset.nombre || 'Cuadrilla';
    if (contenido) cuerpo.replaceChildren(contenido.content.cloneNode(true));
    else {
        const aviso = document.createElement('p');
        aviso.className = 'detalle-vacio';
        aviso.textContent = 'No pudimos mostrar el detalle. Actualiza la página para volver a intentarlo.';
        cuerpo.replaceChildren(aviso);
    }
});

(() => {
    const modal = document.getElementById('modalDetallePersonal');
    if (!modal) return;
    const cuerpo = modal.querySelector('.modal-body');
    const titulo = modal.querySelector('.modal-title');
    const carga = modal.querySelector('[data-personal-carga]');
    const error = modal.querySelector('[data-personal-error]');
    const contenido = modal.querySelector('[data-personal-contenido]');
    const lista = modal.querySelector('[data-personal-cuadrillas]');
    const ubicacion = modal.querySelector('[data-personal-ubicacion]');
    const vacio = modal.querySelector('[data-personal-vacio]');
    const tituloAsignacion = modal.querySelector('[data-personal-titulo-asignacion]');
    let solicitud = 0, ruta = null;

    function limpiar() {
        titulo.textContent = 'Detalle de personal';
        modal.querySelectorAll('[data-personal-dato]').forEach(campo => { campo.textContent = ''; });
        lista.replaceChildren();
        vacio.textContent = '';
        contenido.hidden = true;
        error.hidden = true;
    }
    async function cargar() {
        const turno = ++solicitud;
        limpiar();
        carga.hidden = false;
        cuerpo.setAttribute('aria-busy', 'true');
        try {
            if (!ruta) throw new Error('Detalle no disponible');
            const respuesta = await fetch(ruta, {credentials: 'same-origin', cache: 'no-store'});
            if (!respuesta.ok || respuesta.redirected) throw new Error('Detalle no disponible');
            const datos = await respuesta.json();
            if (turno !== solicitud) return;
            if (!datos.ubicacion || !Array.isArray(datos.cuadrillas) || typeof datos.nombre !== 'string') throw new Error('Detalle no disponible');
            titulo.textContent = datos.nombre;
            modal.querySelectorAll('[data-personal-dato]').forEach(campo => {
                campo.textContent = datos[campo.dataset.personalDato] ?? datos.ubicacion[campo.dataset.personalDato];
            });
            const agrupado = ['jefe', 'planillera'].includes(datos.tipo);
            tituloAsignacion.textContent = datos.tipo === 'jefe' ? 'Supervisi\u00f3n' : 'Asignaci\u00f3n laboral';
            ubicacion.hidden = agrupado;
            lista.className = 'detalle-lista ' + (datos.tipo === 'jefe' ? 'supervision-jefe' : 'asignaciones-planillera');
            lista.setAttribute('aria-label', datos.tipo === 'jefe' ? 'Cuadrillas y cuarteles que supervisa' : 'Cuadrillas y cuarteles asignados');
            lista.hidden = !agrupado || !datos.cuadrillas.length;
            datos.cuadrillas.forEach(grupo => {
                const fila = document.createElement('li');
                fila.textContent = grupo.nombre + ' \u2014 ' + grupo.cuartel;
                lista.append(fila);
            });
            vacio.textContent = datos.tipo === 'jefe' && !datos.supervision_disponible
                ? 'La supervisi\u00f3n a\u00fan no est\u00e1 disponible.' : 'Sin cuadrillas asignadas';
            vacio.hidden = !agrupado || datos.cuadrillas.length > 0;
            contenido.hidden = false;
        } catch (fallo) {
            if (turno === solicitud) error.hidden = false;
        } finally {
            if (turno === solicitud) {
                carga.hidden = true;
                cuerpo.setAttribute('aria-busy', 'false');
            }
        }
    }
    modal.addEventListener('show.bs.modal', evento => {
        ruta = evento.relatedTarget?.dataset.detallePersonal;
        cargar();
    });
    modal.addEventListener('hide.bs.modal', () => { solicitud++; });
    modal.addEventListener('hidden.bs.modal', () => {
        limpiar();
        carga.hidden = true;
        cuerpo.setAttribute('aria-busy', 'false');
        ruta = null;
    });
    modal.querySelector('[data-personal-reintentar]').addEventListener('click', cargar);
})();
