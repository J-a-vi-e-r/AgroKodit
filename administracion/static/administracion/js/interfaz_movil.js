// Comportamiento de presentación; no enviar entregas ni cambiar sus valores.
document.addEventListener('DOMContentLoaded', function () {
    const movil = window.matchMedia('(max-width: 991.98px)');
    document.addEventListener('trabajador-identificado', function () {
        if (!movil.matches) return;
        const resumen = document.getElementById('resumenHuerto');
        const cantidad = document.getElementById('id_cantidad');
        if (resumen) resumen.scrollIntoView({block: 'nearest'});
        if (cantidad && !cantidad.readOnly && !window.matchMedia('(pointer: coarse)').matches) cantidad.focus({preventScroll: true});
    });
    const entregas = document.getElementById('entregas-tab');
    if (entregas) entregas.addEventListener('hide.bs.tab', function () {
        const detener = document.getElementById('detenerQR');
        if (detener && !detener.hidden) detener.click();
    });
});
