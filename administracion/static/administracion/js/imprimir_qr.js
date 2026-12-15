// El contenido del símbolo es exclusivamente el UUID, sin nombres ni direcciones web.
document.addEventListener('DOMContentLoaded', function () {
    const identificador = JSON.parse(document.getElementById('identificadorQR').textContent);
    const boton = document.getElementById('imprimirQR');
    document.getElementById('cerrarQR')?.addEventListener('click', () => {
        if (window.history.length === 1) window.close();
    });
    try {
        const codigo = qrcode(0, 'M');
        codigo.addData(identificador, 'Byte');
        codigo.make();
        document.getElementById('codigoQR').innerHTML = codigo.createSvgTag({cellSize: 8, margin: 32, scalable: true});
        boton.addEventListener('click', function () { window.print(); });
    } catch (error) {
        boton.disabled = true;
        document.getElementById('errorQR').textContent = 'No se pudo generar el QR. Recarga la página.';
    }
});
