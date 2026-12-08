# Aplicação Desktop — Preenchimento de RAT (Murilo Oliveira)

Aplicação em Python com interface gráfica (`tkinter`) voltada ao preenchimento automático da **RAT (Relatório de Atendimento ao Cliente)** a partir da agenda semanal em HTML.

## Comportamento Padrão

1. **PDF da RAT carregado por padrão:** Localiza e carrega automaticamente o arquivo PDF modelo da RAT (ex.: `RAT Manual - IBM (4).pdf`) na inicialização, sem exigir carregamento manual toda vez.
2. **Carregamento semanal do HTML:** Possui botão **Carregar HTML da Semana...** para abrir o arquivo HTML da agenda toda semana.
3. **Filtro padrão por "Murilo Oliveira":** Ao carregar o HTML, aplica automaticamente o filtro para **Murilo Oliveira** (exibindo apenas os chamados dele na prévia e permitindo alterar o seletor caso precise consultar outro painel).
4. **Exportação completa:** Gera na pasta escolhida o **PDF consolidado** com todas as RATs em sequência, os **PDFs individuais** por chamado e o arquivo **`RATs_Murilo_Oliveira_Individuais.zip`**.

## Estrutura Sugerida para o GitHub

```text
app-rat-murilo/
├── app_rat.py                 # Aplicação desktop (interface + extração + geração de PDF)
├── RAT Manual - IBM (4).pdf   # PDF modelo padrão carregado automaticamente
├── requirements.txt           # Dependências Python
├── .gitignore                 # Ignora HTMLs semanais com dados de clientes e PDFs gerados
└── README.md
```

> **Nota sobre LGPD:** Mantenha os arquivos HTML semanais da agenda (que contêm dados de clientes e contatos) fora do versionamento público adicionando `*.html` ao `.gitignore`.

## Como Executar

```bash
pip install -r requirements.txt
python app_rat.py
```
