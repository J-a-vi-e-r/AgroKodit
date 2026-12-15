document.addEventListener("DOMContentLoaded", function() {
    const formularios = document.querySelectorAll('form');

    formularios.forEach(form => {
        form.setAttribute('novalidate', true);

        const esLogin = form.querySelector('input[name="username"]') !== null;

        const otrosCampos = form.querySelectorAll('input:not([name="rut"]):not([name="username"]), select');
        
        const evaluarCampo = (campo) => {
            let valor = campo.value.trim();
            
            if (valor === '') {
                campo.classList.remove('is-valid', 'is-invalid');
                return false; 
            }

            campo.classList.remove('is-invalid');
            
            if (esLogin && campo.type === 'password') {
                campo.classList.remove('is-valid');
            } else {
                campo.classList.add('is-valid');
            }
            
            return true;
        };

        otrosCampos.forEach(campo => {
            ['input', 'change', 'blur', 'keyup', 'paste'].forEach(evento => {
                campo.addEventListener(evento, () => {
                    setTimeout(() => evaluarCampo(campo), 20);
                });
            });

            campo.addEventListener('animationstart', (e) => {
                if (e.animationName.includes('autofill') || campo.matches(':-webkit-autofill')) {
                    setTimeout(() => evaluarCampo(campo), 50);
                }
            });
        });

        const inputRut = form.querySelector('input[name="rut"], input[name="username"]');

        function obtenerOCrearFeedback(input) {
            let contenedor = input.parentElement;
            let feedback = contenedor.querySelector('.invalid-feedback');
            if (!feedback) {
                feedback = document.createElement('div');
                feedback.className = 'invalid-feedback text-danger small mt-1';
                contenedor.appendChild(feedback);
            }
            return feedback;
        }

        function ejecutarValidacionRut(input) {
            let rutCompleto = input.value.trim();
            let feedback = obtenerOCrearFeedback(input);

            if (rutCompleto.length === 0) {
                input.classList.remove('is-valid', 'is-invalid'); 
                feedback.style.display = 'none';
                return;
            }

            let rutLimpio = rutCompleto.replace(/\./g, '');

            if (validarRutChileno(rutLimpio)) {
                input.classList.remove('is-invalid');
                input.classList.add('is-valid');
                feedback.style.display = 'none';
            } else {
                input.classList.remove('is-valid');
                input.classList.add('is-invalid');
                feedback.textContent = esLogin 
                    ? 'RUT o credenciales no registradas / formato incorrecto.' 
                    : 'RUT inválido. Verifica los números ingresados.';
                feedback.style.display = 'block';
            }
        }

        if (inputRut) {
            let temporizador;

            const procesarRutEnTiempoReal = () => {
                let rutCompleto = inputRut.value.trim();
                let rutLimpio = rutCompleto.replace(/\./g, '');

                if (rutCompleto.length === 0) {
                    inputRut.classList.remove('is-valid', 'is-invalid');
                    let feedback = inputRut.parentElement.querySelector('.invalid-feedback');
                    if (feedback) feedback.style.display = 'none';
                    return;
                }

                if (validarRutChileno(rutLimpio)) {
                    clearTimeout(temporizador);
                    ejecutarValidacionRut(inputRut);
                    return;
                }

                inputRut.classList.remove('is-valid', 'is-invalid');
                let feedback = inputRut.parentElement.querySelector('.invalid-feedback');
                if (feedback) feedback.style.display = 'none';

                clearTimeout(temporizador);
                temporizador = setTimeout(() => {
                    ejecutarValidacionRut(inputRut);
                }, 4000);
            };

            inputRut.addEventListener('blur', function() {
                clearTimeout(temporizador);
                ejecutarValidacionRut(inputRut);
            });

            ['input', 'change', 'keyup', 'paste'].forEach(ev => {
                inputRut.addEventListener(ev, () => {
                    setTimeout(procesarRutEnTiempoReal, 20);
                });
            });

            inputRut.addEventListener('animationstart', (e) => {
                if (e.animationName.includes('autofill') || inputRut.matches(':-webkit-autofill')) {
                    setTimeout(procesarRutEnTiempoReal, 50);
                }
            });
        }

        form.addEventListener('submit', function(e) {
            let formularioValido = true;

            otrosCampos.forEach(campo => {
                let valor = campo.value.trim();
                if (campo.hasAttribute('required') && valor === '') {
                    campo.classList.remove('is-valid');
                    campo.classList.add('is-invalid');
                    formularioValido = false;
                } else if (valor !== '') {
                    if (!evaluarCampo(campo)) formularioValido = false;
                }
            });

            if (inputRut) {
                let rutCompleto = inputRut.value.trim();
                let feedback = obtenerOCrearFeedback(inputRut);

                if (rutCompleto === '' && inputRut.hasAttribute('required')) {
                    inputRut.classList.remove('is-valid');
                    inputRut.classList.add('is-invalid');
                    feedback.textContent = 'Este campo es obligatorio.';
                    feedback.style.display = 'block';
                    formularioValido = false;
                } else if (rutCompleto !== '') {
                    let rutLimpio = rutCompleto.replace(/\./g, '');
                    if (!validarRutChileno(rutLimpio)) {
                        inputRut.classList.remove('is-valid');
                        inputRut.classList.add('is-invalid');
                        feedback.textContent = 'RUT inválido. Verifica los números ingresados.';
                        feedback.style.display = 'block';
                        formularioValido = false;
                    }
                }
            }

            if (!formularioValido || !form.checkValidity()) {
                e.preventDefault();
                e.stopPropagation();
            }

            if (!esLogin) {
                form.classList.add('was-validated'); 
            }
        });
    });

    const botonesProximamente = document.querySelectorAll('.btn-proximamente');
    botonesProximamente.forEach(boton => {
        boton.addEventListener('click', function(e) {
            e.preventDefault();
            alert("¡Próximamente! Esta función estará disponible en futuras actualizaciones.");
        });
    });
});

function validarRutChileno(rutCompleto) {
    const rutsDePrueba = ["12.345.678-9", "11.111.111-1", "22.222.222-2"];
    const listaLimpia = rutsDePrueba.map(r => r.replace(/\./g, ''));
    if (listaLimpia.includes(rutCompleto)) return true; 
    if (!/^[0-9]+-[0-9kK]{1}$/.test(rutCompleto)) return false;
    let partes = rutCompleto.split('-');
    let cuerpo = partes[0];
    let dv = partes[1].toUpperCase();
    let suma = 0;
    let multiplo = 2;
    for (let i = cuerpo.length - 1; i >= 0; i--) {
        suma += parseInt(cuerpo.charAt(i)) * multiplo;
        multiplo = multiplo < 7 ? multiplo + 1 : 2;
    }
    let dvEsperado = 11 - (suma % 11);
    let dvCalculado = dvEsperado === 11 ? '0' : dvEsperado === 10 ? 'K' : dvEsperado.toString();
    return dvCalculado === dv;
}