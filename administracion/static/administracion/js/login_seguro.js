// Renovar el token ante cookies rotadas en otra pestaña o formularios restaurados.
// El POST normal de Django mantiene intactas la autenticación y la comprobación CSRF.
document.addEventListener('DOMContentLoaded', function () {
    const formulario = document.getElementById('formLogin');
    if (!formulario) return;
    const boton = formulario.querySelector('button[type="submit"]');
    const mensaje = document.getElementById('errorSesionLogin');
    let consultando = false, autorizado = false;
    formulario.addEventListener('submit', async function (evento) {
        if (evento.defaultPrevented) {
            autorizado = false; consultando = false; boton.disabled = false;
            return;
        }
        if (autorizado) { autorizado = false; return; }
        evento.preventDefault();
        if (consultando) return;
        consultando = true; boton.disabled = true;
        mensaje.hidden = true; mensaje.textContent = '';
        const controlador = new AbortController();
        const espera = window.setTimeout(function () { controlador.abort(); }, 12000);
        try {
            const respuesta = await fetch(window.location.pathname + window.location.search, {
                credentials: 'same-origin', cache: 'no-store', headers: {'Accept': 'text/html'}, signal: controlador.signal,
            });
            if (!respuesta.ok) throw new Error('No se pudo comprobar la sesión.');
            if (respuesta.redirected) {
                const destino = new URL(respuesta.url);
                if (destino.origin !== window.location.origin || destino.pathname === window.location.pathname) throw new Error('Destino de sesión inesperado.');
                window.location.replace(destino.href);
                return;
            }
            const pagina = new DOMParser().parseFromString(await respuesta.text(), 'text/html');
            const token = pagina.querySelector('#formLogin [name="csrfmiddlewaretoken"]');
            if (!token || !token.value || !pagina.querySelector('#id_username')) throw new Error('No se recibió un formulario de acceso válido.');
            formulario.querySelector('[name="csrfmiddlewaretoken"]').value = token.value;
            if (!formulario.checkValidity()) {
                consultando = false; boton.disabled = false; formulario.reportValidity();
                return;
            }
            autorizado = true; boton.disabled = false;
            // Revalidar el formulario y sus validaciones existentes, sin omitirlas.
            formulario.requestSubmit(boton);
        } catch (error) {
            consultando = false; autorizado = false; boton.disabled = false;
            mensaje.textContent = 'No se pudo renovar la sesión. Comprueba la conexión y vuelve a intentarlo.';
            mensaje.hidden = false;
        } finally {
            window.clearTimeout(espera);
        }
    });
    window.addEventListener('pageshow', function () {
        consultando = false; autorizado = false; boton.disabled = false;
    });
});
