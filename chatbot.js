// leitor de qr code
const qrcode = require('qrcode-terminal');
const { Client, Buttons, List, MessageMedia } = require('whatsapp-web.js'); // Mudança Buttons
const client = new Client({
    puppeteer: {
        headless: true,
        args: ['--no-sandbox', '--disable-setuid-sandbox']
    }
});
);
// serviço de leitura do qr code
client.on('qr', qr => {
    qrcode.generate(qr, {small: true});
});
// apos isso ele diz que foi tudo certo
client.on('ready', () => {
    console.log('Tudo certo! WhatsApp conectado.');
});
// E inicializa tudo 
client.initialize();

const delay = ms => new Promise(res => setTimeout(res, ms)); // Função que usamos para criar o delay entre uma ação e outra

// Funil

client.on('message', async msg => {

    if (msg.body.match(/(menu|Menu|dia|tarde|noite|oi|Oi|Olá|olá|ola|Ola)/i) && msg.from.endsWith('@c.us')) {

        const chat = await msg.getChat();

        await delay(3000); //delay de 3 segundos
        await chat.sendStateTyping(); // Simulando Digitação
        await delay(3000); //Delay de 3000 milisegundos mais conhecido como 3 segundos
        const contact = await msg.getContact(); //Pegando o contato
        const name = contact.pushname; //Pegando o nome do contato
        await client.sendMessage(msg.from,'Olá! '+ name.split(" ")[0] + ' 👋 Sou o assistente virtual da VetClin👩‍⚕️. Como posso ajudá-lo hoje? Por favor, digite uma das opções abaixo:\n\n1 - Consulta\n2 - Vacinas\n3 - Exames\n4 - Emergência\n5 - Outras perguntas'); //Primeira mensagem de texto
        
    
        
    }




    if (msg.body !== null && msg.body === '1' && msg.from.endsWith('@c.us')) {
        const chat = await msg.getChat();


        await delay(3000); //delay de 3 segundos
        await chat.sendStateTyping(); // Simulando Digitação
        await delay(3000);
        await client.sendMessage(msg.from, 'Olá! 😊 Que bom ter você por aqui.\n\nPara agendar uma consulta veterinária, precisamos de algumas informações rápidas:\n\n1️⃣ Nome completo do tutor\n\n 2️⃣ Nome e espécie do pet (ex: cão, gato...)\n\n3️⃣ Motivo da consulta\n\n4️⃣ Melhor dia e horário para o atendimento');

        await delay(3000); //delay de 3 segundos
        await chat.sendStateTyping(); // Simulando Digitação
        await delay(3000);
        await client.sendMessage(msg.from, 'Assim que você enviar essas informações, nossa equipe vai verificar a disponibilidade e confirmar o agendamento o mais rápido possível. 💬');



    }

    if (msg.body !== null && msg.body === '2' && msg.from.endsWith('@c.us')) {
        const chat = await msg.getChat();


        await delay(3000); //Delay de 3000 milisegundos mais conhecido como 3 segundos
        await chat.sendStateTyping(); // Simulando Digitação
        await delay(3000);
        await client.sendMessage(msg.from, 'Manter a vacinação do seu pet em dia é essencial para garantir uma vida longa e saudável! ❤️\n\n*Confira abaixo as principais vacinas e valores:*\n\n🐶 CÃES\n🔹 Vacina Polivalente (Antiviral - Importada): R$ 60 a 70\nProtege contra Cinomose, Parvovirose, Coronavirose, Adenovirose, Parainfluenza e Hepatite Infecciosa Canina.\n🔹 Vacina Antirrábica (Raiva): R$ 30\nProtege contra a raiva — doença grave e obrigatória por lei.\n🔹 Vacina contra Gripe Canina (Tosse dos Canis): R$ 90\nRecomendada para cães que frequentam pet shops, creches, hotéis ou convivem com outros animais.\n\n🐱 GATOS\n🔹 Vacina Feline 1 (sem FELV): R$ 100\nProtege contra Rinotraqueíte, Calicivirose e Panleucopenia.\n🔹 Vacina Feline + FELV: R$ 150\nProtege contra as mesmas doenças da Feline 1 e também contra a Leucemia Felina (FELV).\n⚠️ Gatos que serão vacinados pela primeira vez para FELV devem fazer o teste antes da aplicação.');

        await delay(3000); //delay de 3 segundos
        await chat.sendStateTyping(); // Simulando Digitação
        await delay(3000);
        await client.sendMessage(msg.from, '🦠 Cuidados complementares importantes:\n✅ Carrapaticida: aplicar a cada 3 meses para prevenir doenças transmitidas por carrapatos.\n✅ Coleira contra Leishmaniose: essencial para cães, ajuda na proteção contra o mosquito transmissor.\n✅ Vermífugo: administrar regularmente conforme o peso e idade do pet.');
    }

    if (msg.body !== null && msg.body === '3' && msg.from.endsWith('@c.us')) {
        const chat = await msg.getChat();


        await delay(3000); //Delay de 3000 milisegundos mais conhecido como 3 segundos
        await chat.sendStateTyping(); // Simulando Digitação
        await delay(3000);
        await client.sendMessage(msg.from, 'Na Vet Clin, priorizamos a qualidade do atendimento e o bem-estar individual de cada paciente.\nPor isso, realizamos exames apenas mediante consulta veterinária ou com encaminhamento/solicitação de outro profissional.\nDessa forma, garantimos que cada exame seja realmente necessário e interpretado de forma correta, assegurando um diagnóstico preciso e um tratamento adequado. 🐾💙');
        
        await delay(3000); //delay de 3 segundos
        await chat.sendStateTyping(); // Simulando Digitação
        await delay(3000);
        await client.sendMessage(msg.from, '🔍 Exames que realizamos:\n• Hemograma completo\n• Exames Bioquímicos (função hepática, renal, glicose, entre outros)\n• Radiografia\n• Ultrassonografia Abdominal\n• Endoscopia Veterinária\n• Teste de Leishmaniose (Calazar)\n• Teste de Cinomose\n• Teste de Parvovirose\n• Teste FIV/FELV (Leucemia e Imunodeficiência Felina)\n• E diversos outros exames laboratoriais especializados');

    }

    if (msg.body !== null && msg.body === '4' && msg.from.endsWith('@c.us')) {
        const chat = await msg.getChat();

        await delay(3000); //Delay de 3000 milisegundos mais conhecido como 3 segundos
        await chat.sendStateTyping(); // Simulando Digitação
        await delay(3000);
        await client.sendMessage(msg.from, '🚨 Emergências: entre em contato diretamente neste número para solicitar atendimento imediato.');


       


    }

    if (msg.body !== null && msg.body === '5' && msg.from.endsWith('@c.us')) {
        const chat = await msg.getChat();

        await delay(3000); //Delay de 3000 milisegundos mais conhecido como 3 segundos
        await chat.sendStateTyping(); // Simulando Digitação
        await delay(3000);
        await client.sendMessage(msg.from, 'Se você tiver outras dúvidas ou precisar de mais informações, por favor, fale aqui nesse whatsapp ou ligue no (63)99114-0858 ');


    }








});