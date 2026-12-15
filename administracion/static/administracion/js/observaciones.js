(() => {
    const form = document.getElementById('formNota');
    const abrir = document.getElementById('abrirNota');
    const lectura = document.getElementById('lecturaNota');
    const campo = form.elements.texto;
    const estado = document.getElementById('estadoNota');
    const sucio = () => campo.value !== campo.defaultValue;
    let enviando = false;
    function contar() {
        const n = Array.from(campo.value).length;
        document.getElementById('cuentaNota').textContent = n + ' / 500';
        campo.setCustomValidity(n > 500 ? 'El límite es de 500 caracteres.' :
            campo.value.trim() ? '' : 'Escribe una observación.');
    }
    abrir.onclick = () => {
        lectura.hidden = abrir.hidden = true;
        form.hidden = false;
        estado.textContent = '';
        contar();
        campo.focus();
    };
    campo.oninput = contar;
    document.getElementById('cancelarNota').onclick = () => {
        if (sucio() && !confirm('¿Descartar los cambios sin guardar?')) return;
        form.reset();
        form.hidden = true;
        lectura.hidden = abrir.hidden = false;
        estado.textContent = '';
        abrir.focus();
    };
    window.addEventListener('beforeunload', e => {
        if (sucio() || enviando) {
            e.preventDefault();
            e.returnValue = true;
        }
    });
    form.onsubmit = async e => {
        e.preventDefault();
        const accion = e.submitter?.value || 'guardar';
        if (enviando || (accion === 'retirar' && !confirm('¿Retirar la observación de esta jornada?'))) return;
        const datos = new FormData(form);
        datos.set('accion', accion);
        if (accion === 'retirar') datos.delete('texto');
        enviando = true;
        campo.readOnly = true;
        form.querySelectorAll('button').forEach(b => b.disabled = true);
        estado.textContent = 'Guardando…';
        try {
            const r = await fetch(form.action, { method: 'POST', body: datos, cache: 'no-store', redirect: 'error' });
            const resultado = await r.json();
            if (!r.ok || !resultado.ok) {
                estado.textContent = resultado.error || 'Revisa la jornada antes de reintentar.';
                return;
            }
            form.reset();
            const url = new URL(location.href);
            url.searchParams.set('cuadrilla', form.dataset.grupo);
            url.searchParams.set('fecha', datos.get('fecha'));
            url.searchParams.set('seccion', 'resumen');
            url.hash = 'observacion';
            try { sessionStorage.setItem('avisoNota', url.href + '|' + accion); } catch {}
            history.replaceState(history.state, '', url);
            location.reload();
        } catch {
            estado.textContent = 'No se pudo confirmar el guardado. Comprueba la conexión y actualiza antes de reintentar.';
        } finally {
            enviando = false;
            campo.readOnly = false;
            form.querySelectorAll('button').forEach(b => b.disabled = false);
        }
    };
    let aviso;
    try {
        aviso = sessionStorage.getItem('avisoNota');
        sessionStorage.removeItem('avisoNota');
    } catch {}
    if (aviso?.startsWith(location.href + '|')) {
        estado.textContent = aviso.endsWith('|retirar') ? 'Observación retirada.' : 'Observación guardada.';
        estado.focus();
    }
})();
