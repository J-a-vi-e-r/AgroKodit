// Renovar el token ante cookies rotadas en otra pestaña o formularios restaurados.
// El POST normal de Django mantiene intactas la autenticación y la comprobación CSRF.
document.addEventListener('DOMContentLoaded', function () {
    const formulario = document.getElementById('formLogin');
    if (!formulario) return;
    const boton = formulario.querySelector('button[type="submit"]');
    const mensaje = document.getElementById('errorSesionLogin');
    const esperaVisual = boton.querySelector('.acceso-espera');
    const etiqueta = boton.querySelector('.acceso-etiqueta');
    let consultando = false, autorizado = false, controlador;
    function indicar(activo) {
        consultando = activo;
        boton.disabled = activo;
        formulario.setAttribute('aria-busy', String(activo));
        boton.setAttribute('aria-label', activo ? 'Iniciando sesión…' : 'Ingresar');
        etiqueta.hidden = activo;
        esperaVisual.hidden = !activo;
    }
    formulario.addEventListener('submit', async function (evento) {
        if (evento.defaultPrevented) {
            if (autorizado) { autorizado = false; indicar(false); }
            return;
        }
        if (autorizado) { autorizado = false; boton.disabled = true; return; }
        evento.preventDefault();
        if (consultando) return;
        indicar(true);
        mensaje.hidden = true; mensaje.textContent = '';
        const turno = controlador = new AbortController();
        const espera = window.setTimeout(function () { turno.abort(); }, 12000);
        try {
            const respuesta = await fetch(window.location.pathname + window.location.search, {
                credentials: 'same-origin', cache: 'no-store', headers: {'Accept': 'text/html'}, signal: turno.signal,
            });
            if (turno !== controlador) return;
            if (!respuesta.ok) throw new Error('No se pudo comprobar la sesión.');
            if (respuesta.redirected) {
                const destino = new URL(respuesta.url);
                if (destino.origin !== window.location.origin || destino.pathname === window.location.pathname) throw new Error('Destino de sesión inesperado.');
                window.location.replace(destino.href);
                return;
            }
            const pagina = new DOMParser().parseFromString(await respuesta.text(), 'text/html');
            if (controlador !== turno) return;
            const token = pagina.querySelector('#formLogin [name="csrfmiddlewaretoken"]');
            if (!token || !token.value || !pagina.querySelector('#id_username')) throw new Error('No se recibió un formulario de acceso válido.');
            formulario.querySelector('[name="csrfmiddlewaretoken"]').value = token.value;
            if (!formulario.checkValidity()) {
                indicar(false); formulario.reportValidity();
                return;
            }
            autorizado = true; boton.disabled = false;
            // Revalidar el formulario y sus validaciones existentes, sin omitirlas.
            formulario.requestSubmit(boton);
        } catch (error) {
            if (controlador !== turno) return;
            autorizado = false; indicar(false);
            mensaje.textContent = 'No se pudo renovar la sesión. Comprueba la conexión y vuelve a intentarlo.';
            mensaje.hidden = false;
        } finally {
            window.clearTimeout(espera);
        }
    });
    window.addEventListener('pagehide', () => {
        controlador?.abort();
        controlador = null;
    });
    window.addEventListener('pageshow', function (evento) {
        if (evento.persisted) { autorizado = false; indicar(false); }
    });
});
