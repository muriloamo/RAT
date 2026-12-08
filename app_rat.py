#!/usr/bin/env python3
"""
Aplicação Desktop para Preenchimento de RAT (Relatório de Atendimento ao Cliente)
- Carrega por padrão o arquivo PDF modelo da RAT (ex.: "RAT Manual - IBM (4).pdf").
- Permite carregar semanalmente o arquivo HTML da agenda (ex.: AgendaBH.html).
- Filtra automaticamente e por padrão somente pelo técnico "Murilo Oliveira".
- Permite selecionar um único chamado específico para gerar a RAT.
- Permite preencher antes de gerar a RAT:
  * Dados da Intervenção: Sintoma, Causa, Defeito, Solução,
    Data início, Hora início, Data fim, Hora fim, Detalhes da intervenção.
  * Peças Instaladas: Serial Etiqueta Proxxi, Número de série (Peça),
    Descrição, Quantidade, Corretiva ou Consumível.
  * Aceite do Cliente: Nome do cliente, Email do cliente (e Matrícula) +
    tela de assinatura por toque/celular ou mouse inserida no último campo
    ("Assinatura do cliente:").

Autor: Murilo Oliveira
"""

import io
import os
import re
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Dict, List, Optional, Tuple
import zipfile

import pypdf
from lxml import html
from PIL import Image, ImageDraw
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfgen import canvas


TECNICO_PADRAO = "MURILO OLIVEIRA"
MODELO_PADRAO = "RAT Manual - IBM (4).pdf"


def resolver_caminho_modelo(modelo_preferencial: str = MODELO_PADRAO) -> Optional[str]:
    """Localiza o PDF modelo da RAT no diretório atual ou junto ao script."""
    base_dir = os.path.dirname(os.path.abspath(__file__))
    candidatos = [
        modelo_preferencial,
        os.path.join(base_dir, modelo_preferencial),
    ]
    for pasta in (".", base_dir):
        if os.path.isdir(pasta):
            for arq in os.listdir(pasta):
                if arq.lower().startswith("rat manual") and arq.lower().endswith(".pdf"):
                    candidatos.append(os.path.join(pasta, arq))

    for caminho in candidatos:
        if caminho and os.path.isfile(caminho):
            return os.path.abspath(caminho)
    return None


def mapear_paineis_tecnicos(html_path: str) -> List[Tuple[str, str]]:
    """Mapeia os técnicos disponíveis no HTML retornando lista de (panel_id, nome_tecnico)."""
    with open(html_path, "r", encoding="utf-8") as fp:
        doc = html.fromstring(fp.read())

    tecnicos: List[Tuple[str, str]] = []
    for opt in doc.xpath('//select[@id="sel"]/option'):
        val = (opt.get("value") or "").strip()
        txt = opt.text_content().strip()
        if val:
            tecnicos.append((f"p{val}", txt))

    if not tecnicos:
        for div in doc.xpath('//div[starts-with(@id, "p") and string-length(@id) <= 3]'):
            pid = div.get("id", "")
            cards = div.xpath('.//div[contains(@class, "card")]')
            if cards:
                tecnicos.append((pid, f"{pid.upper()} ({len(cards)})"))

    return tecnicos


def encontrar_painel_murilo(
    tecnicos: List[Tuple[str, str]], alvo: str = TECNICO_PADRAO
) -> Optional[str]:
    """Retorna o panel_id correspondente a Murilo Oliveira (filtro padrão)."""
    alvo_norm = alvo.strip().upper()
    for pid, nome in tecnicos:
        if alvo_norm in nome.upper():
            return pid
    return None


def extrair_chamados_por_painel(html_path: str, panel_id: str) -> List[Dict[str, str]]:
    """Extrai e estrutura os chamados de um painel específico na AgendaBH.html."""
    with open(html_path, "r", encoding="utf-8") as fp:
        doc = html.fromstring(fp.read())

    cards = doc.xpath(f'//div[@id="{panel_id}"]//div[contains(@class, "card")]')
    tickets: List[Dict[str, str]] = []

    for c in cards:
        t: Dict[str, str] = {}

        l1 = c.xpath('.//div[contains(@class, "linha1")]')
        l1_parts = [x.strip() for x in l1[0].itertext() if x.strip()] if l1 else []
        t["proxxi"] = l1_parts[0] if l1_parts else ""

        cli_el = c.xpath('.//div[@class="cli"]')
        t["cli"] = cli_el[0].text_content().strip() if cli_el else ""

        cont_el = c.xpath('.//div[@class="contato"]')
        cont_raw = cont_el[0].text_content().strip() if cont_el else ""
        cont_clean = re.sub(r"^[^\wÀ-ÿ]+", "", cont_raw).strip()
        m_tel = re.search(r"(\+?\d[\d\s\(\)\-\/\.]{6,})", cont_clean)
        if m_tel:
            idx = m_tel.start()
            t["nome_cliente"] = cont_clean[:idx].strip(" ,-/")
            t["telefone"] = cont_clean[idx:].strip(" ,-/")
        else:
            t["nome_cliente"] = cont_clean
            t["telefone"] = ""

        site_el = c.xpath('.//div[@class="site"]')
        site_raw = site_el[0].text_content().strip() if site_el else ""
        correcoes_site = {
            "HOSPITAL SAO LUCAS DE GOVERNADOR VALADAR": "HOSPITAL SAO LUCAS DE GOVERNADOR VALADARES",
            "VALLOUREC & SUMITOMO TUBOS DO BRASI": "VALLOUREC & SUMITOMO TUBOS DO BRASIL",
        }
        t["site"] = correcoes_site.get(site_raw, site_raw)

        end_el = c.xpath('.//div[@class="end"]')
        end_raw = end_el[0].text_content().strip() if end_el else ""
        end_clean = re.sub(r"^[^\wÀ-ÿ]+", "", end_raw).strip()
        parts_end = [p.strip() for p in end_clean.split("·")]
        addr_part = parts_end[0] if parts_end else end_clean
        addr_part = re.sub(r"\s*,\s*,+\s*", ", ", addr_part)
        addr_part = re.sub(r"\s*/\s*-\s*-", " -", addr_part)
        addr_part = re.sub(r"\s+", " ", addr_part).strip()

        m_mun = re.search(r"-\s*([A-ZÀ-Ÿ\s\.]+-\s*[A-Z]{2})", addr_part)
        if m_mun:
            t["municipio_uf"] = m_mun.group(1).strip()
            addr_only = addr_part[: m_mun.start()].strip(" ,-/")
        elif len(parts_end) >= 3:
            t["municipio_uf"] = f"{parts_end[-1]} - MG"
            addr_only = addr_part
        else:
            t["municipio_uf"] = "MG"
            addr_only = addr_part

        if len(parts_end) >= 2 and "CEP" in parts_end[1]:
            addr_only += f" - {parts_end[1]}"
        t["endereco"] = addr_only

        dl_map: Dict[str, str] = {}
        for dl in c.xpath(".//dl"):
            for dt, dd in zip(dl.xpath("./dt"), dl.xpath("./dd")):
                if "rat-" in (dt.get("class") or ""):
                    continue
                k = dt.text_content().strip().rstrip(":")
                v = dd.text_content().strip()
                dl_map[k] = v

        t["cham_cliente"] = dl_map.get("Cham. Cliente", "")
        t["cham_3am"] = dl_map.get("Cham. 3AM", "")
        t["status"] = dl_map.get("Status", "")
        t["agendamento"] = dl_map.get("Agendamento", "")
        t["serial"] = dl_map.get("Serial fabricante", "")
        t["defeito"] = re.sub(r"\s+", " ", dl_map.get("Defeito", "")).strip()

        texto_busca = f"{t['defeito']} {t['serial']}"
        if re.search(r"M70[Qq]\s*G3", t["defeito"]):
            equip_tipo = "Desktop"
            modelo = "Lenovo M70q G3"
        elif re.search(r"Monitor|64B7", texto_busca, re.I):
            equip_tipo = "Monitor"
            modelo = "64B7"
        else:
            m_mod = re.search(
                r"\b(20TB|13E1|12RR|21G3|21AJSF7U00|21AJ|21E4)\b", texto_busca
            )
            modelo = m_mod.group(1) if m_mod else t["serial"][:4]
            equip_tipo = "Desktop" if modelo in ("13E1", "12RR") else "Notebook"

        t["tipo_equip"] = equip_tipo
        t["modelo"] = modelo
        t["fabricante"] = "Lenovo"
        tickets.append(t)

    return tickets


def gerar_pdf_rat_unico_bytes(
    base_pdf_path: str,
    ticket: Dict[str, str],
    intervencao: Optional[Dict[str, str]] = None,
    peca_instalada: Optional[Dict[str, str]] = None,
    aceite_nome: str = "",
    aceite_email: str = "",
    aceite_matricula: str = "",
    assinatura_img: Optional[Image.Image] = None,
) -> bytes:
    """
    Gera os bytes de um único PDF de RAT preenchido, incluindo:
    - Dados da Intervenção (Sintoma, Causa, Defeito, Solução, Data/Hora Início e Fim,
      Detalhes da intervenção)
    - Peças Instaladas (Serial Etiqueta Proxxi, Número de série (Peça), Descrição,
      Quantidade, Corretiva ou Consumível)
    - Aceite do Cliente (Nome do cliente, Email do cliente, Matrícula e Assinatura
      no último campo "Assinatura do cliente:").
    """
    interv = intervencao or {}
    peca = peca_instalada or {}

    base_reader = pypdf.PdfReader(base_pdf_path)
    base_page = base_reader.pages[0]

    mb_left = float(base_page.mediabox.left)
    mb_bottom = float(base_page.mediabox.bottom)
    mb_width = float(base_page.mediabox.width)
    mb_height = float(base_page.mediabox.height)

    packet = io.BytesIO()
    c = canvas.Canvas(packet, pagesize=(mb_left + mb_width, mb_bottom + mb_height))

    def draw_str(
        rx: float,
        ry: float,
        text: str,
        font: str = "Helvetica",
        size: float = 5.6,
        max_w: Optional[float] = None,
    ) -> None:
        if not text or not str(text).strip():
            return
        x = mb_left + rx
        y = mb_bottom + ry
        c.setFont(font, size)
        if max_w:
            lines = simpleSplit(str(text).strip(), font, size, max_w)
            c.drawString(x, y, lines[0] if lines else "")
        else:
            c.drawString(x, y, str(text).strip())

    # Cabeçalho do Cliente e Chamado
    draw_str(27.5, 429.3, ticket["cli"], "Helvetica-Bold", 5.8, max_w=145)
    draw_str(
        222.5,
        429.3,
        f"{ticket['proxxi']} (3AM: {ticket['cham_3am']})",
        "Helvetica-Bold",
        5.8,
        max_w=165,
    )

    draw_str(57.0, 420.1, ticket["site"], "Helvetica", 5.4, max_w=116)
    draw_str(224.5, 420.1, ticket["cham_cliente"], "Helvetica-Bold", 5.8, max_w=163)

    draw_str(34.5, 410.9, ticket["endereco"], "Helvetica", 5.0, max_w=139)
    draw_str(221.5, 410.9, ticket["nome_cliente"], "Helvetica", 5.5, max_w=166)

    draw_str(43.5, 402.1, ticket["municipio_uf"], "Helvetica", 5.5, max_w=130)
    draw_str(224.0, 402.1, ticket["telefone"], "Helvetica", 5.5, max_w=163)

    # Detalhes do Equipamento
    draw_str(66.0, 370.3, ticket["tipo_equip"], "Helvetica", 5.8, max_w=107)
    draw_str(207.5, 370.3, ticket["fabricante"], "Helvetica", 5.8, max_w=180)

    draw_str(29.0, 361.7, ticket["modelo"], "Helvetica", 5.8, max_w=144)
    draw_str(223.5, 361.7, ticket["serial"], "Helvetica-Bold", 5.8, max_w=164)

    # Defeito Reportado (bloco superior)
    font_d = "Helvetica"
    size_d = 5.0
    c.setFont(font_d, size_d)
    first_lines = simpleSplit(ticket["defeito"], font_d, size_d, 326.0)
    if first_lines:
        l1_txt = first_lines[0]
        c.drawString(mb_left + 61.0, mb_bottom + 354.0, l1_txt)
        rest = ticket["defeito"][len(l1_txt) :].lstrip()
        if rest:
            next_lines = simpleSplit(rest, font_d, size_d, 381.0)
            for idx_l, nl in enumerate(next_lines[:2]):
                if idx_l == 1 and len(next_lines) > 2:
                    nl = nl[:-3] + "..."
                c.drawString(
                    mb_left + 7.5, mb_bottom + 354.0 - (idx_l + 1) * 6.0, nl
                )

    # Dados da Intervenção:
    # Sintoma: y=298.6 | Causa: y=289.7 | Defeito: y=280.8 | Solução: y=272.0
    draw_str(33.0, 298.8, interv.get("sintoma", ""), "Helvetica", 5.5, max_w=352)
    draw_str(29.0, 289.9, interv.get("causa", ""), "Helvetica", 5.5, max_w=356)
    draw_str(30.5, 281.0, interv.get("defeito", ""), "Helvetica", 5.5, max_w=355)
    draw_str(33.0, 272.2, interv.get("solucao", ""), "Helvetica", 5.5, max_w=352)

    # Linha Data Início / Hora Início / Data Fim / Hora Fim (y=263.3)
    # No PDF modelo: "Data Início: ____/____/____" (x0=14.65) | "Hora Início:  ______:______  Data Fim: ____/____/____" (x0=97.09) | "Data Fim :  ______:______ " (x0=285.37)
    draw_str(46.5, 263.4, interv.get("data_inicio", ""), "Helvetica-Bold", 5.4, max_w=46)
    draw_str(128.0, 263.4, interv.get("hora_inicio", ""), "Helvetica-Bold", 5.4, max_w=42)
    draw_str(206.5, 263.4, interv.get("data_fim", ""), "Helvetica-Bold", 5.4, max_w=42)
    draw_str(315.5, 263.4, interv.get("hora_fim", ""), "Helvetica-Bold", 5.4, max_w=55)

    # Detalhes da intervenção (rótulo em y=241.0, área até y=226.5)
    det_txt = interv.get("detalhes", "").strip()
    if det_txt:
        det_txt_clean = re.sub(r"\s+", " ", det_txt)
        det_lines = simpleSplit(det_txt_clean, "Helvetica", 5.3, 315.0)
        if det_lines:
            c.setFont("Helvetica", 5.3)
            c.drawString(mb_left + 73.0, mb_bottom + 241.2, det_lines[0])
            resto_det = det_txt_clean[len(det_lines[0]) :].lstrip()
            if resto_det:
                extra_det = simpleSplit(resto_det, "Helvetica", 5.3, 380.0)
                for idx_d, dl_txt in enumerate(extra_det[:2]):
                    if idx_d == 1 and len(extra_det) > 2:
                        dl_txt = dl_txt[:-3] + "..."
                    c.drawString(
                        mb_left + 8.0, mb_bottom + 241.2 - (idx_d + 1) * 6.2, dl_txt
                    )

    # Peças Instaladas — primeira linha da tabela abaixo do cabeçalho (y=193.35 -> linha 1 em y=185.3)
    # Colunas observadas no PDF:
    # Serial Etiqueta Proxxi: x0=23.41..78.28 (x ~ 24)
    # NUMERO DE SERIE (PEÇA): x0=98.41..173.36 (x ~ 99)
    # Descrição: x0=199.93..225.56 (x ~ 180)
    # Quantidade: x0=273.01..302.83 (x ~ 274)
    # Corretiva ou Consumível: x0=327.37..391.09 (x ~ 329)
    peca_y = 185.5
    draw_str(24.0, peca_y, peca.get("serial_proxxi", ""), "Helvetica", 5.3, max_w=70)
    draw_str(99.0, peca_y, peca.get("numero_serie_peca", ""), "Helvetica", 5.3, max_w=74)
    draw_str(179.0, peca_y, peca.get("descricao", ""), "Helvetica", 5.3, max_w=92)
    draw_str(275.0, peca_y, peca.get("quantidade", ""), "Helvetica", 5.3, max_w=48)
    draw_str(329.0, peca_y, peca.get("tipo_peca", ""), "Helvetica", 5.3, max_w=60)

    # Campos finais de Aceite da Intervenção
    if aceite_nome.strip():
        draw_str(53.0, 41.9, aceite_nome.strip(), "Helvetica", 5.6, max_w=192)

    if aceite_email.strip():
        draw_str(52.0, 33.2, aceite_email.strip(), "Helvetica", 5.6, max_w=193)

    if aceite_matricula.strip():
        draw_str(305.0, 41.9, aceite_matricula.strip(), "Helvetica", 5.6, max_w=85)

    if assinatura_img is not None:
        sig_rgba = assinatura_img.convert("RGBA")
        bbox = sig_rgba.getbbox()
        if bbox:
            cropped = sig_rgba.crop(bbox)
            img_buf = io.BytesIO()
            cropped.save(img_buf, format="PNG")
            img_buf.seek(0)
            img_reader = ImageReader(img_buf)
            box_x = mb_left + 64.0
            box_y = mb_bottom + 14.5
            max_box_w = 135.0
            max_box_h = 17.5
            iw, ih = cropped.size
            scale = min(max_box_w / float(iw), max_box_h / float(ih))
            draw_w = iw * scale
            draw_h = ih * scale
            c.drawImage(
                img_reader,
                box_x,
                box_y + (max_box_h - draw_h) / 2.0,
                width=draw_w,
                height=draw_h,
                mask="auto",
            )

    c.save()
    packet.seek(0)
    overlay_reader = pypdf.PdfReader(packet)

    writer = pypdf.PdfWriter(clone_from=base_pdf_path)
    writer.pages[0].merge_page(overlay_reader.pages[0])

    out_stream = io.BytesIO()
    writer.write(out_stream)
    return out_stream.getvalue()


class JanelaAssinaturaCliente(tk.Toplevel):
    """
    Tela de assinatura para o cliente assinar com o dedo na tela (touch/celular)
    ou com mouse/caneta, com botão de Limpar e Confirmar.
    """

    def __init__(
        self,
        parent: tk.Misc,
        nome_cliente: str = "",
        assinatura_atual: Optional[Image.Image] = None,
    ) -> None:
        super().__init__(parent)
        self.title("Assinatura do Cliente — Tela de Toque")
        self.geometry("640x360")
        self.minsize(480, 280)
        self.transient(parent)
        self.grab_set()

        self.resultado_img: Optional[Image.Image] = None
        self._canvas_w = 580
        self._canvas_h = 190
        self._pil_img = Image.new("RGBA", (self._canvas_w, self._canvas_h), (255, 255, 255, 0))
        self._pil_draw = ImageDraw.Draw(self._pil_img)
        self._ultimo_ponto: Optional[Tuple[float, float]] = None
        self._traco_ativo = False

        topo_txt = (
            f"Assinatura do cliente: {nome_cliente}"
            if nome_cliente.strip()
            else "Peça para o cliente assinar na área abaixo (dedo na tela ou mouse):"
        )
        ttk.Label(
            self,
            text=topo_txt,
            font=("Segoe UI", 10, "bold"),
        ).pack(padx=12, pady=(10, 4), anchor="w")

        ttk.Label(
            self,
            text="Toque e arraste para assinar. Ao terminar, clique em Confirmar Assinatura.",
            foreground="#555",
        ).pack(padx=12, pady=(0, 6), anchor="w")

        borda = tk.Frame(self, bg="#222", bd=2, relief="solid")
        borda.pack(fill="both", expand=True, padx=12, pady=4)

        self.canvas = tk.Canvas(
            borda,
            bg="#FFFFFF",
            cursor="crosshair",
            highlightthickness=0,
        )
        self.canvas.pack(fill="both", expand=True)

        self.canvas.bind("<ButtonPress-1>", self._iniciar_traco)
        self.canvas.bind("<B1-Motion>", self._mover_traco)
        self.canvas.bind("<ButtonRelease-1>", self._finalizar_traco)
        self.canvas.bind("<Configure>", self._redimensionar_canvas)

        barra_btn = ttk.Frame(self)
        barra_btn.pack(fill="x", padx=12, pady=10)

        ttk.Button(barra_btn, text="Limpar", command=self.limpar).pack(side="left")
        ttk.Button(barra_btn, text="Cancelar", command=self.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(
            barra_btn,
            text="Confirmar Assinatura",
            command=self.confirmar,
        ).pack(side="right")

        if assinatura_atual is not None:
            self.after(80, lambda: self._carregar_assinatura_existente(assinatura_atual))

    def _redimensionar_canvas(self, event: tk.Event) -> None:
        w = max(200, int(event.width))
        h = max(120, int(event.height))
        if w == self._canvas_w and h == self._canvas_h:
            return
        nova_img = Image.new("RGBA", (w, h), (255, 255, 255, 0))
        nova_img.paste(self._pil_img.resize((w, h), Image.Resampling.BILINEAR), (0, 0))
        self._canvas_w = w
        self._canvas_h = h
        self._pil_img = nova_img
        self._pil_draw = ImageDraw.Draw(self._pil_img)

    def _carregar_assinatura_existente(self, img: Image.Image) -> None:
        w = max(200, self.canvas.winfo_width())
        h = max(120, self.canvas.winfo_height())
        red = img.resize((w, h), Image.Resampling.BILINEAR)
        self._pil_img.paste(red, (0, 0), red if red.mode == "RGBA" else None)
        self._pil_draw = ImageDraw.Draw(self._pil_img)
        bbox = self._pil_img.getbbox()
        if bbox:
            x0, y0, x1, y1 = bbox
            self.canvas.create_line(x0, y0, x1, y1, fill="#0d47a1", width=3, tags="sig")

    def _iniciar_traco(self, event: tk.Event) -> None:
        self._traco_ativo = True
        x, y = float(event.x), float(event.y)
        self._ultimo_ponto = (x, y)
        r = 2.0
        self.canvas.create_oval(x - r, y - r, x + r, y + r, fill="#0d47a1", outline="#0d47a1", tags="sig")
        self._pil_draw.ellipse((x - 2.2, y - 2.2, x + 2.2, y + 2.2), fill=(13, 71, 161, 255))

    def _mover_traco(self, event: tk.Event) -> None:
        if not self._traco_ativo or self._ultimo_ponto is None:
            return
        x, y = float(event.x), float(event.y)
        x0, y0 = self._ultimo_ponto
        self.canvas.create_line(
            x0,
            y0,
            x,
            y,
            fill="#0d47a1",
            width=3.5,
            capstyle=tk.ROUND,
            smooth=True,
            tags="sig",
        )
        self._pil_draw.line((x0, y0, x, y), fill=(13, 71, 161, 255), width=4)
        self._ultimo_ponto = (x, y)

    def _finalizar_traco(self, _event: tk.Event) -> None:
        self._traco_ativo = False
        self._ultimo_ponto = None

    def limpar(self) -> None:
        self.canvas.delete("sig")
        self._pil_img = Image.new("RGBA", (self._canvas_w, self._canvas_h), (255, 255, 255, 0))
        self._pil_draw = ImageDraw.Draw(self._pil_img)
        self._ultimo_ponto = None

    def confirmar(self) -> None:
        if self._pil_img.getbbox() is None:
            messagebox.showwarning(
                "Assinatura vazia",
                "Por favor, faça a assinatura na tela antes de confirmar.",
                parent=self,
            )
            return
        self.resultado_img = self._pil_img.copy()
        self.destroy()


class RatApp:
    """Interface gráfica da aplicação de preenchimento de RAT."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Preenchimento de RAT — Murilo Oliveira")
        self.root.geometry("880x780")
        self.root.minsize(740, 620)

        self.modelo_path: Optional[str] = resolver_caminho_modelo()
        self.html_path: Optional[str] = None
        self.tecnicos: List[Tuple[str, str]] = []
        self.tickets_tecnico: List[Dict[str, str]] = []
        self.ticket_selecionado: Optional[Dict[str, str]] = None
        self.assinatura_img: Optional[Image.Image] = None

        self._construir_ui()
        self._atualizar_status_modelo()

    def _construir_ui(self) -> None:
        pad = {"padx": 10, "pady": 4}

        # Área rolável para acomodar confortavelmente todos os campos
        container = ttk.Frame(self.root)
        container.pack(fill="both", expand=True)

        v_canvas = tk.Canvas(container, highlightthickness=0)
        scrollbar = ttk.Scrollbar(container, orient="vertical", command=v_canvas.yview)
        self.scroll_frame = ttk.Frame(v_canvas)

        self.scroll_frame.bind(
            "<Configure>",
            lambda e: v_canvas.configure(scrollregion=v_canvas.bbox("all")),
        )
        v_window = v_canvas.create_window((0, 0), window=self.scroll_frame, anchor="nw")
        v_canvas.configure(yscrollcommand=scrollbar.set)

        def _ajustar_largura_scroll(event: tk.Event) -> None:
            v_canvas.itemconfig(v_window, width=event.width)

        v_canvas.bind("<Configure>", _ajustar_largura_scroll)
        v_canvas.bind_all(
            "<MouseWheel>",
            lambda e: v_canvas.yview_scroll(int(-1 * (e.delta / 120)), "units"),
        )

        v_canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        parent = self.scroll_frame

        # 1. PDF Modelo
        frame_pdf = ttk.LabelFrame(parent, text="1. PDF Modelo da RAT (Carregado por Padrão)")
        frame_pdf.pack(fill="x", **pad)

        self.lbl_modelo = ttk.Label(frame_pdf, text="Verificando modelo...", foreground="#333")
        self.lbl_modelo.pack(side="left", padx=10, pady=5, fill="x", expand=True)

        ttk.Button(frame_pdf, text="Trocar PDF...", command=self.selecionar_pdf).pack(
            side="right", padx=10, pady=5
        )

        # 2. HTML Semanal + Filtro Padrão Murilo Oliveira
        frame_html = ttk.LabelFrame(parent, text="2. Agenda Semanal (HTML) e Filtro de Técnico")
        frame_html.pack(fill="x", **pad)

        linha_arq = ttk.Frame(frame_html)
        linha_arq.pack(fill="x", padx=10, pady=(5, 2))

        self.lbl_html = ttk.Label(
            linha_arq, text="Nenhum arquivo HTML carregado.", foreground="#666"
        )
        self.lbl_html.pack(side="left", fill="x", expand=True)

        ttk.Button(
            linha_arq, text="Carregar HTML da Semana...", command=self.carregar_html
        ).pack(side="right")

        linha_filtro = ttk.Frame(frame_html)
        linha_filtro.pack(fill="x", padx=10, pady=(2, 5))

        ttk.Label(linha_filtro, text="Técnico (padrão Murilo Oliveira):").pack(side="left")

        self.combo_tecnico = ttk.Combobox(linha_filtro, state="readonly", width=36)
        self.combo_tecnico.pack(side="left", padx=8)
        self.combo_tecnico.bind("<<ComboboxSelected>>", self._ao_mudar_tecnico)

        ttk.Button(
            linha_filtro, text="Filtrar Murilo Oliveira", command=self._aplicar_filtro_murilo
        ).pack(side="left")

        # 3. Seleção Individual de UM Chamado
        frame_chamado = ttk.LabelFrame(
            parent, text="3. Escolher Chamado Específico para Preencher a RAT"
        )
        frame_chamado.pack(fill="x", **pad)

        linha_sel = ttk.Frame(frame_chamado)
        linha_sel.pack(fill="x", padx=10, pady=(5, 3))

        ttk.Label(linha_sel, text="Chamado selecionado:").pack(side="left")

        self.combo_chamado = ttk.Combobox(linha_sel, state="readonly", width=68)
        self.combo_chamado.pack(side="left", padx=8, fill="x", expand=True)
        self.combo_chamado.bind("<<ComboboxSelected>>", self._ao_escolher_chamado)

        self.txt_detalhe_chamado = scrolledtext.ScrolledText(
            frame_chamado, height=4, font=("Consolas", 9), state="disabled"
        )
        self.txt_detalhe_chamado.pack(fill="x", padx=10, pady=(2, 6))

        # 4. Campos da Intervenção (antes de Nome, Email e Assinatura)
        frame_interv = ttk.LabelFrame(
            parent, text="4. Dados da Intervenção (Preencher Antes do Aceite)"
        )
        frame_interv.pack(fill="x", **pad)

        g_int = ttk.Frame(frame_interv)
        g_int.pack(fill="x", padx=10, pady=6)
        g_int.columnconfigure(1, weight=1)
        g_int.columnconfigure(3, weight=1)

        self.var_sintoma = tk.StringVar()
        self.var_causa = tk.StringVar()
        self.var_defeito_int = tk.StringVar()
        self.var_solucao = tk.StringVar()
        self.var_data_inicio = tk.StringVar()
        self.var_hora_inicio = tk.StringVar()
        self.var_data_fim = tk.StringVar()
        self.var_hora_fim = tk.StringVar()
        self.var_detalhes_int = tk.StringVar()

        ttk.Label(g_int, text="Sintoma:").grid(row=0, column=0, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(g_int, textvariable=self.var_sintoma).grid(
            row=0, column=1, columnspan=3, sticky="ew", pady=2
        )

        ttk.Label(g_int, text="Causa:").grid(row=1, column=0, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(g_int, textvariable=self.var_causa).grid(
            row=1, column=1, columnspan=3, sticky="ew", pady=2
        )

        ttk.Label(g_int, text="Defeito:").grid(row=2, column=0, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(g_int, textvariable=self.var_defeito_int).grid(
            row=2, column=1, columnspan=3, sticky="ew", pady=2
        )

        ttk.Label(g_int, text="Solução:").grid(row=3, column=0, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(g_int, textvariable=self.var_solucao).grid(
            row=3, column=1, columnspan=3, sticky="ew", pady=2
        )

        # Linha Data início / Hora início / Data fim / Hora fim
        sub_dh = ttk.Frame(g_int)
        sub_dh.grid(row=4, column=0, columnspan=4, sticky="ew", pady=3)

        ttk.Label(sub_dh, text="Data início:").pack(side="left")
        ttk.Entry(sub_dh, textvariable=self.var_data_inicio, width=12).pack(
            side="left", padx=(4, 12)
        )

        ttk.Label(sub_dh, text="Hora início:").pack(side="left")
        ttk.Entry(sub_dh, textvariable=self.var_hora_inicio, width=9).pack(
            side="left", padx=(4, 12)
        )

        ttk.Label(sub_dh, text="Data fim:").pack(side="left")
        ttk.Entry(sub_dh, textvariable=self.var_data_fim, width=12).pack(
            side="left", padx=(4, 12)
        )

        ttk.Label(sub_dh, text="Hora fim:").pack(side="left")
        ttk.Entry(sub_dh, textvariable=self.var_hora_fim, width=9).pack(side="left", padx=(4, 0))

        ttk.Label(g_int, text="Detalhes da intervenção:").grid(
            row=5, column=0, sticky="w", padx=(0, 6), pady=2
        )
        ttk.Entry(g_int, textvariable=self.var_detalhes_int).grid(
            row=5, column=1, columnspan=3, sticky="ew", pady=2
        )

        # 5. Peças Instaladas
        frame_pecas = ttk.LabelFrame(parent, text="5. Peças Instaladas")
        frame_pecas.pack(fill="x", **pad)

        g_pec = ttk.Frame(frame_pecas)
        g_pec.pack(fill="x", padx=10, pady=6)
        g_pec.columnconfigure(1, weight=1)
        g_pec.columnconfigure(3, weight=1)

        self.var_peca_serial_proxxi = tk.StringVar()
        self.var_peca_num_serie = tk.StringVar()
        self.var_peca_descricao = tk.StringVar()
        self.var_peca_quantidade = tk.StringVar()
        self.var_peca_tipo = tk.StringVar()

        ttk.Label(g_pec, text="Serial Etiqueta Proxxi:").grid(
            row=0, column=0, sticky="w", padx=(0, 6), pady=2
        )
        ttk.Entry(g_pec, textvariable=self.var_peca_serial_proxxi, width=26).grid(
            row=0, column=1, sticky="ew", padx=(0, 12), pady=2
        )

        ttk.Label(g_pec, text="Número de série (Peça):").grid(
            row=0, column=2, sticky="w", padx=(0, 6), pady=2
        )
        ttk.Entry(g_pec, textvariable=self.var_peca_num_serie, width=26).grid(
            row=0, column=3, sticky="ew", pady=2
        )

        ttk.Label(g_pec, text="Descrição:").grid(
            row=1, column=0, sticky="w", padx=(0, 6), pady=2
        )
        ttk.Entry(g_pec, textvariable=self.var_peca_descricao, width=26).grid(
            row=1, column=1, sticky="ew", padx=(0, 12), pady=2
        )

        ttk.Label(g_pec, text="Quantidade:").grid(
            row=1, column=2, sticky="w", padx=(0, 6), pady=2
        )
        ttk.Entry(g_pec, textvariable=self.var_peca_quantidade, width=26).grid(
            row=1, column=3, sticky="ew", pady=2
        )

        ttk.Label(g_pec, text="Corretiva ou Consumível:").grid(
            row=2, column=0, sticky="w", padx=(0, 6), pady=2
        )
        self.combo_peca_tipo = ttk.Combobox(
            g_pec,
            textvariable=self.var_peca_tipo,
            values=["", "Corretiva", "Consumível"],
            width=24,
        )
        self.combo_peca_tipo.grid(row=2, column=1, sticky="ew", padx=(0, 12), pady=2)

        # 6. Campos Finais da RAT (Nome, Email e Assinatura do Cliente)
        frame_aceite = ttk.LabelFrame(
            parent, text="6. Campos Finais da RAT (Nome, Email e Assinatura do Cliente)"
        )
        frame_aceite.pack(fill="x", **pad)

        grid_campos = ttk.Frame(frame_aceite)
        grid_campos.pack(fill="x", padx=10, pady=(6, 4))
        grid_campos.columnconfigure(1, weight=1)

        ttk.Label(grid_campos, text="Nome do cliente:").grid(
            row=0, column=0, sticky="w", padx=(0, 6), pady=2
        )
        self.var_aceite_nome = tk.StringVar()
        ttk.Entry(grid_campos, textvariable=self.var_aceite_nome, width=36).grid(
            row=0, column=1, sticky="ew", padx=(0, 14), pady=2
        )

        ttk.Label(grid_campos, text="Matrícula do cliente:").grid(
            row=0, column=2, sticky="w", padx=(0, 6), pady=2
        )
        self.var_aceite_matricula = tk.StringVar()
        ttk.Entry(grid_campos, textvariable=self.var_aceite_matricula, width=20).grid(
            row=0, column=3, sticky="ew", pady=2
        )

        ttk.Label(grid_campos, text="Email do cliente:").grid(
            row=1, column=0, sticky="w", padx=(0, 6), pady=2
        )
        self.var_aceite_email = tk.StringVar()
        ttk.Entry(grid_campos, textvariable=self.var_aceite_email, width=36).grid(
            row=1, column=1, sticky="ew", padx=(0, 14), pady=2
        )

        linha_ass = ttk.Frame(frame_aceite)
        linha_ass.pack(fill="x", padx=10, pady=(4, 8))

        ttk.Button(
            linha_ass,
            text="Abrir Tela de Assinatura do Cliente...",
            command=self.abrir_tela_assinatura,
        ).pack(side="left")

        self.lbl_status_assinatura = ttk.Label(
            linha_ass,
            text="Assinatura: não capturada ainda",
            foreground="#b71c1c",
        )
        self.lbl_status_assinatura.pack(side="left", padx=12)

        ttk.Button(
            linha_ass, text="Limpar Assinatura", command=self.limpar_assinatura_salva
        ).pack(side="right")

        # 7. Gerar PDF da RAT Escolhida
        frame_acao = ttk.Frame(parent)
        frame_acao.pack(fill="x", padx=10, pady=(6, 12))

        self.lbl_resumo = ttk.Label(
            frame_acao, text="Carregue o HTML e escolha 1 chamado para gerar a RAT."
        )
        self.lbl_resumo.pack(side="left")

        self.btn_gerar = ttk.Button(
            frame_acao,
            text="Gerar PDF da RAT Escolhida...",
            command=self.gerar_pdf_chamado_escolhido,
            state="disabled",
        )
        self.btn_gerar.pack(side="right")

    def _atualizar_status_modelo(self) -> None:
        if self.modelo_path and os.path.isfile(self.modelo_path):
            self.lbl_modelo.config(
                text=f"Modelo carregado: {os.path.basename(self.modelo_path)}",
                foreground="#1b5e20",
            )
        else:
            self.lbl_modelo.config(
                text="PDF modelo não encontrado automaticamente. Clique em 'Trocar PDF...'.",
                foreground="#b71c1c",
            )

    def selecionar_pdf(self) -> None:
        caminho = filedialog.askopenfilename(
            title="Selecione o PDF modelo da RAT",
            filetypes=[("Arquivos PDF", "*.pdf"), ("Todos os arquivos", "*.*")],
        )
        if caminho:
            self.modelo_path = caminho
            self._atualizar_status_modelo()
            self._avaliar_botao_gerar()

    def carregar_html(self) -> None:
        caminho = filedialog.askopenfilename(
            title="Carregar arquivo HTML da agenda semanal",
            filetypes=[("Arquivos HTML", "*.html;*.htm"), ("Todos os arquivos", "*.*")],
        )
        if not caminho:
            return

        try:
            tecnicos = mapear_paineis_tecnicos(caminho)
        except Exception as exc:
            messagebox.showerror(
                "Erro ao ler HTML",
                "Não foi possível ler o HTML:\n" + str(exc),
            )
            return

        if not tecnicos:
            messagebox.showwarning(
                "Técnicos não encontrados",
                "Não foi possível identificar painéis de técnicos no arquivo HTML selecionado.",
            )
            return

        self.html_path = caminho
        self.tecnicos = tecnicos
        self.lbl_html.config(
            text=f"HTML carregado: {os.path.basename(caminho)}", foreground="#1b5e20"
        )
        self.combo_tecnico["values"] = [nome for _, nome in self.tecnicos]

        panel_murilo = encontrar_painel_murilo(self.tecnicos, TECNICO_PADRAO)
        if panel_murilo:
            for idx, (pid, _) in enumerate(self.tecnicos):
                if pid == panel_murilo:
                    self.combo_tecnico.current(idx)
                    break
            self._carregar_chamados_painel(panel_murilo)
        else:
            self.tickets_tecnico = []
            self._atualizar_lista_chamados([])
            messagebox.showinfo(
                "Filtro Murilo Oliveira",
                "O arquivo HTML foi carregado, mas não há chamados para 'Murilo Oliveira' neste arquivo.",
            )

        self._avaliar_botao_gerar()

    def _aplicar_filtro_murilo(self) -> None:
        if not self.html_path or not self.tecnicos:
            return
        panel_murilo = encontrar_painel_murilo(self.tecnicos, TECNICO_PADRAO)
        if not panel_murilo:
            messagebox.showwarning(
                "Filtro padrão", "Técnico 'Murilo Oliveira' não encontrado no HTML atual."
            )
            return
        for idx, (pid, _) in enumerate(self.tecnicos):
            if pid == panel_murilo:
                self.combo_tecnico.current(idx)
                break
        self._carregar_chamados_painel(panel_murilo)
        self._avaliar_botao_gerar()

    def _ao_mudar_tecnico(self, _event: object = None) -> None:
        if not self.tecnicos or not self.html_path:
            return
        idx = self.combo_tecnico.current()
        if 0 <= idx < len(self.tecnicos):
            panel_id, _ = self.tecnicos[idx]
            self._carregar_chamados_painel(panel_id)
            self._avaliar_botao_gerar()

    def _carregar_chamados_painel(self, panel_id: str) -> None:
        if not self.html_path:
            return
        self.tickets_tecnico = extrair_chamados_por_painel(self.html_path, panel_id)
        self._atualizar_lista_chamados(self.tickets_tecnico)

    def _atualizar_lista_chamados(self, tickets: List[Dict[str, str]]) -> None:
        opcoes = [
            f"#{i:02d} | Proxxi {t['proxxi']} | 3AM {t['cham_3am']} | {t['site']} ({t['modelo']})"
            for i, t in enumerate(tickets, 1)
        ]
        self.combo_chamado["values"] = opcoes
        if opcoes:
            self.combo_chamado.current(0)
            self._selecionar_indice_chamado(0)
        else:
            self.combo_chamado.set("")
            self.ticket_selecionado = None
            self._exibir_detalhes_chamado(None)
            self.lbl_resumo.config(text="Nenhum chamado disponível para seleção.")

    def _ao_escolher_chamado(self, _event: object = None) -> None:
        idx = self.combo_chamado.current()
        self._selecionar_indice_chamado(idx)
        self._avaliar_botao_gerar()

    def _selecionar_indice_chamado(self, idx: int) -> None:
        if 0 <= idx < len(self.tickets_tecnico):
            item = self.tickets_tecnico[idx]
            self.ticket_selecionado = item
            self._exibir_detalhes_chamado(item)
            if not self.var_aceite_nome.get().strip() and item.get("nome_cliente"):
                self.var_aceite_nome.set(item["nome_cliente"])
            if not self.var_peca_serial_proxxi.get().strip() and item.get("proxxi"):
                self.var_peca_serial_proxxi.set(item["proxxi"])
            self.lbl_resumo.config(
                text=f"Selecionado: Proxxi {item['proxxi']} — {item['site']}"
            )
        else:
            self.ticket_selecionado = None
            self._exibir_detalhes_chamado(None)

    def _exibir_detalhes_chamado(self, item: Optional[Dict[str, str]]) -> None:
        self.txt_detalhe_chamado.config(state="normal")
        self.txt_detalhe_chamado.delete("1.0", tk.END)
        if not item:
            self.txt_detalhe_chamado.insert(
                tk.END, "Escolha um chamado no seletor acima para visualizar os dados.\n"
            )
        else:
            texto = (
                f"Cliente: {item['cli']} | Site: {item['site']} | Cidade: {item['municipio_uf']}\n"
                f"Chamado Proxxi: {item['proxxi']} | 3AM: {item['cham_3am']} | Cliente: {item['cham_cliente']}\n"
                f"Equipamento: {item['tipo_equip']} | Modelo: {item['modelo']} | Serial: {item['serial']}\n"
                f"Defeito: {item['defeito']}\n"
            )
            self.txt_detalhe_chamado.insert(tk.END, texto)
        self.txt_detalhe_chamado.config(state="disabled")

    def abrir_tela_assinatura(self) -> None:
        nome_ref = self.var_aceite_nome.get().strip() or (
            self.ticket_selecionado.get("nome_cliente", "") if self.ticket_selecionado else ""
        )
        janela = JanelaAssinaturaCliente(
            self.root,
            nome_cliente=nome_ref,
            assinatura_atual=self.assinatura_img,
        )
        self.root.wait_window(janela)
        if janela.resultado_img is not None:
            self.assinatura_img = janela.resultado_img
            self.lbl_status_assinatura.config(
                text="Assinatura confirmada e pronta para o campo final da RAT",
                foreground="#1b5e20",
            )

    def limpar_assinatura_salva(self) -> None:
        self.assinatura_img = None
        self.lbl_status_assinatura.config(
            text="Assinatura: não capturada ainda",
            foreground="#b71c1c",
        )

    def _avaliar_botao_gerar(self) -> None:
        modelo_ok = bool(self.modelo_path and os.path.isfile(self.modelo_path))
        chamado_ok = self.ticket_selecionado is not None
        self.btn_gerar.config(state="normal" if (modelo_ok and chamado_ok) else "disabled")

    def gerar_pdf_chamado_escolhido(self) -> None:
        if not self.modelo_path or not os.path.isfile(self.modelo_path):
            messagebox.showerror("Modelo ausente", "Selecione o arquivo PDF modelo da RAT.")
            return
        if self.ticket_selecionado is None:
            messagebox.showwarning("Nenhum chamado escolhido", "Escolha um chamado primeiro.")
            return

        item = self.ticket_selecionado
        safe_site = re.sub(r"[^A-Za-z0-9]+", "_", item["site"]).strip("_")[:25]
        nome_sugerido = f"RAT_Proxxi_{item['proxxi']}_{safe_site}.pdf"

        caminho_saida = filedialog.asksaveasfilename(
            title="Salvar PDF da RAT do chamado escolhido",
            initialfile=nome_sugerido,
            defaultextension=".pdf",
            filetypes=[("Arquivos PDF", "*.pdf")],
        )
        if not caminho_saida:
            return

        intervencao_dados = {
            "sintoma": self.var_sintoma.get(),
            "causa": self.var_causa.get(),
            "defeito": self.var_defeito_int.get(),
            "solucao": self.var_solucao.get(),
            "data_inicio": self.var_data_inicio.get(),
            "hora_inicio": self.var_hora_inicio.get(),
            "data_fim": self.var_data_fim.get(),
            "hora_fim": self.var_hora_fim.get(),
            "detalhes": self.var_detalhes_int.get(),
        }

        peca_dados = {
            "serial_proxxi": self.var_peca_serial_proxxi.get(),
            "numero_serie_peca": self.var_peca_num_serie.get(),
            "descricao": self.var_peca_descricao.get(),
            "quantidade": self.var_peca_quantidade.get(),
            "tipo_peca": self.var_peca_tipo.get(),
        }

        try:
            pdf_bytes = gerar_pdf_rat_unico_bytes(
                base_pdf_path=self.modelo_path,
                ticket=item,
                intervencao=intervencao_dados,
                peca_instalada=peca_dados,
                aceite_nome=self.var_aceite_nome.get(),
                aceite_email=self.var_aceite_email.get(),
                aceite_matricula=self.var_aceite_matricula.get(),
                assinatura_img=self.assinatura_img,
            )
            with open(caminho_saida, "wb") as fp:
                fp.write(pdf_bytes)

            messagebox.showinfo(
                "RAT Gerada",
                f"RAT do chamado Proxxi {item['proxxi']} gerada com sucesso!\n\n"
                f"Arquivo salvo em:\n{caminho_saida}",
            )
        except Exception as exc:
            messagebox.showerror(
                "Erro ao gerar PDF",
                "Ocorreu um erro ao gerar o PDF:\n" + str(exc),
            )


def main() -> None:
    root = tk.Tk()
    RatApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
