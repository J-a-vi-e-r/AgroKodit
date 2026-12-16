// La marca distingue accesos, nunca sustituye la cookie HttpOnly.
(() => {
    'use strict';
    const datos = document.currentScript.dataset;
    const clave = 'agrokodit.plazo.v1';
    const leer = () => {
        try { return JSON.parse(localStorage.getItem(clave)); } catch { return null; }
    };
    const local = datos.publica === 'si';
    const anterior = leer();
    if (!local && !datos.marca) {
        if (datos.loginActual === 'si' && anterior) {
            try { localStorage.removeItem(clave); } catch {}
        }
        return;
    }
    const acceso = local ? anterior : {id: datos.marca, fin: Date.parse(datos.fin)};
    const marca = acceso?.id;
    const cerrojo = 'agro_bloqueo_' + marca;
    const navegador = 'agro_local_' + location.port;
    const cookie = valor => document.cookie.split('; ').includes(valor);
    const opciones = '; Path=/; SameSite=Strict' + (location.protocol === 'https:' ? '; Secure' : '');
    const inicio = Date.now(), referencia = performance.now();
    const ahora = () => Math.max(Date.now(), inicio + performance.now() - referencia);
    let cerrado = false;
    if (!local && !cookie(cerrojo + '=1')) {
        try {
            document.cookie = navegador + '=' + marca + opciones +
                (datos.recordada === 'si' ? '; Expires=' + new Date(acceso.fin).toUTCString() : '');
            if (anterior?.id !== marca || anterior.fin !== acceso.fin)
                localStorage.setItem(clave, JSON.stringify(acceso));
        } catch { /* Sin persistencia solo se admite la pantalla online. */ }
    }
    function vigente() {
        return !cerrado && !!marca && acceso.fin > ahora() && !cookie(cerrojo + '=1') &&
            leer()?.id === marca && cookie(navegador + '=' + marca);
    }
    function bloquear(motivo = 'Sesión bloqueada', revocar = true, salida = false) {
        if (cerrado) return;
        cerrado = true;
        if (revocar && marca) {
            document.cookie = cerrojo + '=1' + opciones + '; Max-Age=90000';
            try { if (leer()?.id === marca) localStorage.removeItem(clave); } catch {}
        }
        document.documentElement.classList.add('acceso-cerrado');
        document.dispatchEvent(new Event('agro-bloqueo'));
        function pantalla() {
            for (const nodo of document.querySelectorAll('.offcanvas.show, .modal.show')) {
                const componente = nodo.classList.contains('modal') ? 'Modal' : 'Offcanvas';
                window.bootstrap?.[componente]?.getInstance(nodo)?.hide();
            }
            for (const nodo of document.body.children) nodo.inert = true;
            const panel = document.createElement('main');
            panel.id = 'accesoBloqueado';
            panel.innerHTML = '<h1 tabindex="-1"></h1><p>Conéctate e inicia sesión de nuevo. Las entregas pendientes se conservan en este dispositivo.</p><a>Iniciar sesión</a><p role="status"></p>';
            panel.firstChild.textContent = motivo;
            const enlace = panel.querySelector('a');
            enlace.href = datos.login;
            enlace.onclick = evento => {
                if (!navigator.onLine) {
                    evento.preventDefault();
                    panel.lastChild.textContent = 'Todavía no hay conexión. Reintenta cuando tengas señal.';
                }
            };
            document.body.append(panel);
            panel.firstChild.focus();
        }
        if (salida) {
            // El POST nativo lleva a login. Si se interrumpe, la vista sigue protegida.
            const espera = document.createElement('main');
            espera.id = 'accesoBloqueado';
            espera.setAttribute('role', 'status');
            espera.textContent = 'Cerrando sesión…';
            document.body.append(espera);
            const informar = () => {
                if (!espera.isConnected) return;
                espera.remove();
                document.cookie = cerrojo + '=1' + opciones + '; Max-Age=90000';
                pantalla();
            };
            window.addEventListener('pageshow', informar, {once:true});
            setTimeout(informar, 12000);
        } else if (document.body) pantalla();
        else document.addEventListener('DOMContentLoaded', pantalla, {once:true});
    }
    function revisar() {
        if (!vigente()) {
            bloquear(acceso?.fin <= ahora() ? 'Tu sesión venció' : 'Sesión bloqueada');
            return;
        }
        if (!document.body || acceso.fin - ahora() > 1800000 || document.getElementById('avisoPlazo')) return;
        try { if (sessionStorage.getItem(clave) === marca) return; } catch {}
        const aviso = document.createElement('aside');
        aviso.id = 'avisoPlazo';
        aviso.setAttribute('role', 'status');
        const hora = new Date(acceso.fin).toLocaleTimeString('es-CL', {timeZone:'America/Santiago',hour:'2-digit',minute:'2-digit'});
        aviso.textContent = 'Tu sesión vence a las ' + hora + ' (Chile). Necesitarás conexión para volver a entrar.';
        const boton = document.createElement('button');
        boton.textContent = 'Entendido';
        boton.onclick = () => {
            aviso.hidden = true;
            try { sessionStorage.setItem(clave, marca); } catch {}
        };
        aviso.append(boton);
        document.body.append(aviso);
    }
    window.PlazoAgro = {marca, vigente, bloquear};
    document.addEventListener('DOMContentLoaded', () => {
        revisar();
        document.getElementById('bloquearLocal')?.addEventListener('click', () => bloquear());
    }, true);
    document.addEventListener('submit', evento => {
        if (!vigente()) { evento.preventDefault(); revisar(); return; }
        if (new URL(evento.target.action, location.href).pathname === datos.logout) {
            if (!document.dispatchEvent(new Event('agro-antes-salir', {cancelable:true}))) {
                evento.preventDefault();
                return;
            }
            if (!navigator.onLine) { evento.preventDefault(); bloquear(); }
            else if (!evento.defaultPrevented) {
                try { localStorage.removeItem(clave); } catch {}
                bloquear('No se pudo confirmar el cierre de sesión', false, true);
            }
        }
    }, true);
    for (const tipo of ['click','keydown']) document.addEventListener(tipo, evento => {
        if (vigente() || evento.target.closest?.('#accesoBloqueado')) return;
        evento.preventDefault(); evento.stopImmediatePropagation(); revisar();
    }, true);
    window.addEventListener('storage', evento => { if (evento.key === clave || !evento.key) revisar(); });
    window.addEventListener('pageshow', revisar);
    document.addEventListener('visibilitychange', revisar);
    setInterval(revisar, 1000);
    revisar();
})();
