document.addEventListener("DOMContentLoaded", function() {
    const selectPredio = document.getElementById('select-predio');
    const selectHuerto = document.getElementById('select-huerto');
    const selectCuartel = document.getElementById('select-cuartel');
    const divHuerto = document.getElementById('div-huerto');
    const divCuartel = document.getElementById('div-cuartel');

    if (!selectPredio || !selectHuerto || !selectCuartel) return;

    function enlazar(principal, destino, contenedor, ruta, etiqueta) {
        let solicitud = 0;
        const estado = document.createElement('div');
        estado.className = 'form-text';
        estado.setAttribute('role', 'status');
        estado.setAttribute('aria-live', 'polite');
        estado.hidden = true;
        const reintentar = document.createElement('button');
        reintentar.type = 'button';
        reintentar.className = 'btn btn-outline-success btn-sm mt-2';
        reintentar.textContent = 'Reintentar';
        reintentar.hidden = true;
        contenedor.append(estado, reintentar);

        function limpiar() {
            solicitud++;
            destino.replaceChildren(new Option('-- Seleccione un ' + etiqueta + ' --', ''));
            destino.disabled = true;
            destino.setAttribute('aria-busy', 'false');
            contenedor.style.display = 'none';
            estado.hidden = true;
            reintentar.hidden = true;
        }

        async function cargar(seleccion = '') {
            limpiar();
            const valor = principal.value, turno = solicitud;
            const vigente = () => turno === solicitud && principal.value === valor;
            if (!valor) return;
            contenedor.style.display = 'block';
            destino.setAttribute('aria-busy', 'true');
            estado.className = 'form-text';
            estado.textContent = 'Cargando opciones...';
            estado.hidden = false;
            try {
                const respuesta = await fetch(ruta + encodeURIComponent(valor), {credentials: 'same-origin'});
                if (!respuesta.ok || respuesta.redirected) throw new Error('Respuesta no disponible');
                const datos = await respuesta.json();
                if (!Array.isArray(datos)) throw new Error('Respuesta no disponible');
                if (!vigente()) return;
                datos.forEach(dato => destino.append(new Option(dato.nombre, dato.id)));
                destino.disabled = datos.length === 0;
                estado.hidden = datos.length > 0;
                estado.textContent = 'No hay opciones disponibles.';
                if (seleccion && datos.some(dato => String(dato.id) === seleccion)) {
                    destino.value = seleccion;
                    return true;
                }
                if (datos.length) contenedor.scrollIntoView({behavior: 'smooth', block: 'nearest'});
            } catch (error) {
                if (!vigente()) return;
                estado.className = 'form-text text-danger';
                estado.textContent = 'No se pudieron cargar las opciones. Revisa tu conexi\u00f3n o sesi\u00f3n y reintenta.';
                estado.hidden = false;
                reintentar.hidden = false;
            } finally {
                if (vigente()) destino.setAttribute('aria-busy', 'false');
            }
        }
        reintentar.addEventListener('click', () => cargar());
        return {cargar, limpiar};
    }

    const huertos = enlazar(selectPredio, selectHuerto, divHuerto, '/cargar_huertos/?predio_id=', 'Huerto');
    const cuarteles = enlazar(selectHuerto, selectCuartel, divCuartel, '/cargar_cuarteles/?huerto_id=', 'Cuartel');
    selectPredio.addEventListener('change', function() {
        cuarteles.limpiar();
        huertos.cargar();
    });
    selectHuerto.addEventListener('change', () => cuarteles.cargar());
    selectPredio.form.addEventListener('reset', function() {
        huertos.limpiar();
        cuarteles.limpiar();
    });

    if (selectPredio.value) {
        const predioInicial = selectPredio.value;
        const huertoInicial = selectHuerto.dataset.seleccion;
        const cuartelInicial = selectCuartel.value;
        cuarteles.limpiar();
        huertos.cargar(huertoInicial).then(restaurado => {
            if (restaurado && selectPredio.value === predioInicial && selectHuerto.value === huertoInicial) {
                cuarteles.cargar(cuartelInicial);
            }
        });
    }
});
