# VetMonitor Export

Programa para Windows que **recebe** os dados do monitor multiparamétrico pela rede e
**exporta** para Excel, PDF e CSV. Ele substitui o programa chinês "Animal Data Trend
System" (PDTS) e não precisa do dongle USB.

## Como instalar

1. No GitHub, abra **Releases → VetMonitor Export (versão mais recente)**.
2. Baixe `VetMonitorExport.exe` e dê dois cliques para abrir. Não precisa instalar nada.
   - Se o Windows mostrar "O Windows protegeu o computador", clique em **Mais informações → Executar assim mesmo**.

## Como usar

### 1. Receber do monitor
1. Ligue o PC e o monitor na **mesma rede** (cabo ou Wi-Fi).
2. **Feche o programa chinês**, se ele estiver aberto, porque os dois usam as mesmas portas.
3. Na aba **"1. Receber do monitor"**, clique em **Iniciar recebimento**.
   Na primeira vez, o Windows pede permissão do Firewall: clique em **Permitir acesso**
   e marque as redes privadas e públicas.
4. No monitor, faça a exportação ou o envio dos dados para o PC, do mesmo jeito que era
   feito com o programa chinês.
5. Os arquivos ficam salvos em `Documentos\PDTS\data`, a mesma pasta do programa original.
   Os PDFs enviados pelo monitor ficam em `Documentos\PDTS\report`.

### 2. Abrir e exportar
1. Na aba **"2. Abrir e exportar"**, clique no exame na lista. Arquivos de outra pasta
   podem ser abertos em **"Abrir outro arquivo..."**.
2. Escolha o **intervalo das tendências**: 1 segundo, 1 minuto, 5 minutos e assim por diante.
3. Clique em:
   - **Exportar Excel**: planilha com as abas Paciente, Tendências (FC, SpO2, FR,
     temperatura, ST, pressão invasiva…), PNI e Eventos.
   - **Exportar PDF**: relatório com os dados do paciente, um resumo (mínimo, média e
     máximo), os gráficos de tendência e uma tira de 10 s do ECG.
   - **Exportar CSV**: tendências, PNI e **todas as ondas** (ECG a 250 amostras/s,
     respiração, pletismografia…) amostra por amostra.
   - **♥ Laudo de ECG (PDF)**: traçado em papel milimetrado (25 ou 50 mm/s, 5/10/20 mm/mV,
     com pulso de calibração), FC mínima/média/máxima, intervalo R-R, SDNN, RMSSD, gráfico de
     FC batimento a batimento, plot de Lorenz e histograma. Dá para preencher espécie, raça,
     tutor, solicitante, comentários e conclusões. Se os canais ECG 1 e ECG 2 forem D1 e D2,
     o programa calcula as 6 derivações (D1, D2, D3, aVR, aVL, aVF).
   - **Diagnóstico**: gera um arquivo técnico. Se algum valor sair estranho, envie esse
     arquivo junto com o arquivo do exame para ajuste.

## Observações

- O formato do arquivo foi reconstruído analisando o programa original e conferido com um
  exame real (04/11/2026). FC, FR, temperatura, SpO2 e pulso batem. O "Parâmetro 24 (?)"
  ainda não foi identificado.
- O arquivo traz as **12 horas** da memória do monitor; os exportes mostram só o período com dados.
- O monitor guarda as **ondas (ECG, pleth, resp, CO2) só dos últimos 15 minutos** antes do envio.
  No primeiro exame real elas vieram como linha reta (sem sinal), embora a FC estivesse sendo
  registrada. Se acontecer, o laudo de ECG avisa em vez de gerar um traçado vazio.
- O arquivo do monitor não diz quantas unidades valem 1 mV. O laudo de ECG usa 32 unidades = 1 mV
  como padrão. Para calibrar: no monitor, ligue o sinal de calibração de 1 mV (CAL) por alguns
  segundos durante a gravação; no laudo, escolha esse trecho e clique em
  **"Medir no sinal de calibração"**. O valor fica salvo para os próximos laudos.
- Medidas de onda P, QRS, QT e eixo não são calculadas automaticamente. Escreva-as nos comentários.
- Nos CSV, os valores das ondas saem **brutos** (0 a 255).
- Para EtCO2/FiCO2 e os parâmetros de gases, a unidade não foi confirmada.

## Para desenvolvedores

```bash
cd monitor-export
pip install -r requirements.txt pytest
python -m pytest tests                    # testes
python -m vetmonitor                      # abre a janela
python -m vetmonitor receber              # recebe pela linha de comando
python -m vetmonitor exportar ARQ --excel saida.xlsx --pdf saida.pdf --csv pasta
python -m vetmonitor diagnostico ARQ
```

O `.exe` é gerado automaticamente pelo GitHub Actions
(`.github/workflows/monitor-export.yml`) a cada alteração nesta pasta.

### Resumo do formato

| Parte | Conteúdo |
|---|---|
| 0x000–0x147 | Paciente: leito, nome (UTF-16), sexo, prontuário, nascimento, altura, peso, veterinário, tipo sanguíneo, admissão, tipo, setor |
| blocos | N registros de 1 s + rodapé de 40 bytes (versão, bytes de dados, nº de registros, máscara de ondas, máscara de parâmetros, horário Unix final) |
| registro | tendências (int32 evento + 26 × int16), PNI (18 × int32), ondas de 1 byte por amostra |

Rede: anúncio UDP na porta 5002 a cada 1 s; o monitor envia por TCP para a porta 5004
(dados) ou 5003 (PDF) no formato `int32 total, int32 tam_nome, QString nome, bytes`.
