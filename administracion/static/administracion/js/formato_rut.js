// La búsqueda es mixta: no recortar ni transformar nombres.
window.AgroFormatoRut = {
    busqueda(campo) {
        const texto = campo.value;
        if (!/^\s*\d[\d.\sKk-]*$/.test(texto)) return;
        const valor = texto.replace(/[.\s-]/g, '').slice(0, 9).toUpperCase();
        const conDigito = valor.length >= 8 || /-\s*[0-9kK]\s*$/.test(texto);
        const cuerpo = conDigito && valor.length > 1 ? valor.slice(0, -1) : valor;
        campo.value = cuerpo.replace(/\B(?=(\d{3})+(?!\d))/g, '.') +
            (conDigito && valor.length > 1 ? '-' + valor.slice(-1) : '');
    },
};

document.addEventListener("DOMContentLoaded", function() {
    
    document.body.addEventListener('input', function (e) {
        if (e.target.name === 'rut' || e.target.name === 'username') {
            let valor = e.target.value.replace(/[^0-9kK]/g, ''); 
            
            if (valor.length >= 8) {
                let cuerpo = valor.slice(0, -1);
                let dv = valor.slice(-1).toUpperCase();
                
                cuerpo = cuerpo.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
                e.target.value = cuerpo + '-' + dv;
            } 
            else if (valor.length > 0) {
                e.target.value = valor.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
            } else {
                e.target.value = '';
            }
        }
    });

});

document.addEventListener('submit', function (e) {
    if (e.defaultPrevented) return;

    let campoRut = e.target.querySelector('input[name="rut"]') || e.target.querySelector('input[name="username"]');
    
    if (campoRut) {
        let inputOculto = document.createElement('input');
        inputOculto.type = 'hidden';
        inputOculto.name = campoRut.name;
        inputOculto.value = campoRut.value.replace(/\./g, '');

        campoRut.removeAttribute('name');
        e.target.appendChild(inputOculto);
    }
});
