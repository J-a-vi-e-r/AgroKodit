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
        contar();
        form.hidden = true;
        lectura.hidden = abrir.hidden = false;
        estado.textContent = '';
        abrir.focus();
    };
    document.addEventListener('agro-antes-salir', evento => {
        if (enviando || (sucio() && !confirm('¿Descartar la observación sin guardar y cerrar sesión?'))) {
            evento.preventDefault();
            estado.focus();
            return;
        }
        campo.value = campo.defaultValue;
    });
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
        estado.classList.add('en-proceso');
        estado.textContent = accion === 'retirar' ? 'Retirando observación…' : 'Guardando observación…';
        try {
            const r = await fetch(form.action, { method: 'POST', body: datos, cache: 'no-store', redirect: 'error' });
            const resultado = await r.json();
            if (!r.ok || !resultado.ok) {
                estado.textContent = resultado.error || 'Revisa la jornada antes de reintentar.';
                return;
            }
            // Aplicar la versión aceptada, incluso si el servidor normalizó el texto.
            campo.value = campo.defaultValue = resultado.texto;
            form.elements.version.value = resultado.version;
            contar();
            const texto = document.createElement('p'), cambio = document.createElement('p');
            texto.style.whiteSpace = 'pre-line';
            texto.textContent = resultado.texto || 'Sin observaciones.';
            cambio.className = 'small text-muted';
            cambio.textContent = [resultado.texto ? 'Último cambio' : 'Retirada',
                resultado.nombre || 'Jefe de cuadrilla', resultado.momento].join(' · ');
            lectura.replaceChildren(texto, cambio);
            form.querySelector('[value="retirar"]').hidden = !resultado.texto;
            abrir.lastChild.textContent = resultado.texto ? 'Editar observación' : 'Agregar observación';
            form.hidden = true;
            lectura.hidden = abrir.hidden = false;
            estado.textContent = accion === 'retirar' ? 'Observación retirada.' : 'Observación guardada.';
            estado.focus();
        } catch {
            estado.textContent = 'No se pudo confirmar el guardado. Comprueba la conexión y actualiza antes de reintentar.';
        } finally {
            estado.classList.remove('en-proceso');
            enviando = false;
            campo.readOnly = false;
            form.querySelectorAll('button').forEach(b => b.disabled = false);
        }
    };
})();
