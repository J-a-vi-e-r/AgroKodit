(() => {
    const form = document.getElementById('listaAsistencia');
    const todos = document.getElementById('todosPresentes');
    const estado = document.getElementById('estadoLista');
    const radios = [...form.querySelectorAll('input[type=radio]')];
    const guardar = form.querySelector('[type=submit]');
    let enviando = false;

    function actualizar() {
        const marcas = radios.filter(r => r.checked).map(r => r.value);
        form.querySelectorAll('[data-estado]').forEach(n => marcas.push(n.dataset.estado));
        form.querySelectorAll('[data-cuenta]').forEach(n => {
            n.textContent = marcas.filter(m => m === n.dataset.cuenta).length;
        });
        form.querySelectorAll('.aviso-produccion').forEach(n => {
            const ausente = n.closest('.fila-asistencia').querySelector('input[value=A]');
            if (ausente) n.hidden = !ausente.checked;
        });
        const cambios = radios.some(r => r.checked !== r.defaultChecked);
        guardar.disabled = enviando || !cambios;
        estado.textContent = cambios
            ? 'Cambios sin guardar' : 'Sin cambios pendientes';
    }

    actualizar();
    todos.hidden = false;
    todos.addEventListener('click', () => {
        radios.filter(r => r.value === 'P').forEach(r => { r.checked = true; });
        actualizar();
    });
    form.addEventListener('change', actualizar);
    window.addEventListener('pageshow', actualizar);

    form.addEventListener('submit', async evento => {
        evento.preventDefault();
        if (enviando || guardar.disabled) return;
        const body = new FormData(form);
        enviando = true;
        guardar.disabled = todos.disabled = true;
        radios.forEach(r => { r.disabled = true; });
        form.setAttribute('aria-busy', 'true');
        estado.textContent = 'Guardando asistencia…';
        try {
            const respuesta = await fetch(form.action, {
                method: 'POST', body, redirect: 'error',
                headers: {'X-Requested-With': 'XMLHttpRequest'}
            });
            const datos = await respuesta.json();
            if (respuesta.ok && datos.guardada === true) {
                form.removeAttribute('aria-busy');
                estado.textContent = 'Asistencia guardada';
                location.replace(form.action);
                return;
            }
            estado.textContent = datos.error || 'Revisa la lista antes de reintentar.';
        } catch {
            estado.textContent = 'Sin confirmación. Comprueba tu conexión y vuelve a guardar.';
        }
        form.removeAttribute('aria-busy');
        enviando = false;
        guardar.disabled = todos.disabled = false;
        radios.forEach(r => { r.disabled = false; });
    });
})();
