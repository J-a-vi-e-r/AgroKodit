// Solo cambia la visibilidad: no lee, guarda ni modifica la contraseña.
document.addEventListener('DOMContentLoaded', () => {
    const campo = document.getElementById('id_password');
    const boton = document.getElementById('mostrarPassword');
    if (!campo || !boton) return;
    function mostrar(visible) {
        campo.type = visible ? 'text' : 'password';
        boton.setAttribute('aria-pressed', String(visible));
        boton.setAttribute('aria-label', visible ? 'Ocultar contraseña' : 'Mostrar contraseña');
        boton.querySelector('i').className = visible ? 'bi bi-eye-slash' : 'bi bi-eye';
    }
    boton.addEventListener('click', () => mostrar(campo.type === 'password'));
    window.addEventListener('pageshow', () => mostrar(false));
    window.addEventListener('pagehide', () => mostrar(false));
    campo.form.addEventListener('submit', () => mostrar(false));
});
