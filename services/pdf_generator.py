import os
import re
import tempfile
from fpdf import FPDF
from datetime import datetime
from html import unescape
from database import get_fs

class PDF(FPDF):
    def header(self):
        # Logo could be added here if available locally
        self.set_text_color(0, 0, 0)
        self.set_font("helvetica", "B", 15)
        self.cell(self.epw, 10, "Copie d'Examen Candidat", border=0, align="C", new_x="LMARGIN", new_y="NEXT")
        self.ln(15)

    def footer(self):
        self.set_y(-15)
        self.set_text_color(0, 0, 0)
        self.set_font("helvetica", "I", 8)
        self.cell(self.epw, 10, f"Page {self.page_no()}/{{nb}}", 0, 0, "C")

def html_to_plain_text(html: str) -> str:
    """Convert RichTextEditor HTML to plain text for PDF output."""
    if not html:
        return ""
    text = re.sub(r'<br\s*/?>', '\n', html, flags=re.IGNORECASE)
    text = re.sub(r'</p>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'</li>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'<li[^>]*>', '  - ', text, flags=re.IGNORECASE)
    text = re.sub(r'<h[1-6][^>]*>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'</h[1-6]>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'</tr>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'</td>', ' | ', text, flags=re.IGNORECASE)
    text = re.sub(r'</th>', ' | ', text, flags=re.IGNORECASE)
    text = re.sub(r'<[^>]+>', '', text)
    text = unescape(text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()

def sanitize_text(text: str) -> str:
    """Removes or replaces characters not supported by standard FPDF2 helvetica (latin-1)."""
    if not isinstance(text, str):
        return str(text)
    
    replacements = {
        '’': "'", '‘': "'", '“': '"', '”': '"',
        '–': '-', '—': '-', '…': '...', '€': 'EUR', 'œ': 'oe', 'Œ': 'OE',
        '\u2028': '\n', '\u2029': '\n', '•': '-'
    }
    
    for old, new in replacements.items():
        text = text.replace(old, new)
        
    return text.encode('latin-1', 'ignore').decode('latin-1')


def _is_empty_answer(value: str) -> bool:
    return not html_to_plain_text(value or "").strip()


def _section_header(pdf: FPDF, title: str) -> None:
    """Bandeau de section ("Section 1 : …"), comme les titres du sujet."""
    # Pas de bandeau orphelin en bas de page : il doit précéder au moins une question
    if pdf.will_page_break(35):
        pdf.add_page()
    pdf.ln(2)
    pdf.set_font("helvetica", "B", 11)
    pdf.set_text_color(255, 255, 255)
    pdf.set_fill_color(26, 35, 126)
    pdf.multi_cell(pdf.epw, 7, " " + sanitize_text(title), fill=True, new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)
    pdf.set_fill_color(255, 255, 255)
    pdf.ln(3)


def _draw_box(pdf: FPDF, x: float, y: float, checked: bool, size: float = 3.6) -> None:
    """Case à cocher dessinée (les polices PDF standard n'ont pas ☐/☒)."""
    pdf.set_draw_color(60, 60, 60)
    pdf.set_line_width(0.3)
    pdf.rect(x, y, size, size)
    if checked:
        pdf.set_draw_color(46, 125, 50)
        pdf.set_line_width(0.6)
        pdf.line(x + 0.6, y + 0.6, x + size - 0.6, y + size - 0.6)
        pdf.line(x + size - 0.6, y + 0.6, x + 0.6, y + size - 0.6)
    pdf.set_draw_color(0, 0, 0)
    pdf.set_line_width(0.2)


def _checkbox_line(pdf: FPDF, text: str, checked: bool) -> None:
    """Proposition de QCM : case (cochée si choisie) + texte, sur plusieurs lignes si besoin."""
    indent = 4
    box_w = 7
    if pdf.will_page_break(6):
        pdf.add_page()
    y = pdf.get_y()
    _draw_box(pdf, pdf.l_margin + indent, y + 1.2, checked)
    pdf.set_xy(pdf.l_margin + indent + box_w, y)
    pdf.set_font("helvetica", "B" if checked else "", 10)
    pdf.set_text_color(46, 125, 50) if checked else pdf.set_text_color(40, 40, 40)
    pdf.multi_cell(pdf.epw - indent - box_w, 6, text, new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)


def _inline_checkbox(pdf: FPDF, label: str, checked: bool) -> None:
    """Case + libellé sur la même ligne (Vrai / Faux)."""
    x, y = pdf.get_x(), pdf.get_y()
    _draw_box(pdf, x, y + 1.2, checked)
    pdf.set_xy(x + 5.5, y)
    pdf.set_font("helvetica", "B" if checked else "", 10)
    pdf.set_text_color(46, 125, 50) if checked else pdf.set_text_color(40, 40, 40)
    pdf.cell(22, 6, label)
    pdf.set_text_color(0, 0, 0)


def _no_answer(pdf: FPDF) -> None:
    pdf.set_x(pdf.l_margin + 4)
    pdf.set_font("helvetica", "I", 9)
    pdf.set_text_color(204, 0, 0)
    pdf.cell(pdf.epw - 4, 6, "Aucune reponse fournie.", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)


def _html_for_fpdf(html: str) -> str:
    """
    Adapte le HTML de l'éditeur (Tiptap) à ce que write_html de fpdf2 sait rendre :
    pas de <p> imbriqués dans les cellules/puces, pas de <colgroup>, barré → texte normal.
    """
    h = sanitize_text(html)
    h = re.sub(r"<colgroup>.*?</colgroup>", "", h, flags=re.IGNORECASE | re.DOTALL)
    h = re.sub(r"</?(tbody|thead|s|del|strike|mark|span|div)(\s[^>]*)?>", "", h, flags=re.IGNORECASE)
    h = re.sub(r"\s(style|class|colspan|rowspan|colwidth|data-[\w-]+)=\"[^\"]*\"", "", h, flags=re.IGNORECASE)
    h = re.sub(r"<h[1-6][^>]*>", "<b>", h, flags=re.IGNORECASE)
    h = re.sub(r"</h[1-6]>", "</b><br>", h, flags=re.IGNORECASE)

    # Paragraphes dans une cellule ou une puce → retour à la ligne simple
    def _flatten(m: re.Match) -> str:
        inner = re.sub(r"<p[^>]*>", "", m.group(2), flags=re.IGNORECASE)
        inner = re.sub(r"</p>\s*$", "", inner, flags=re.IGNORECASE)
        inner = re.sub(r"</p>", "<br>", inner, flags=re.IGNORECASE)
        return f"<{m.group(1)}>{inner}</{m.group(1)}>"
    h = re.sub(r"<(td|th|li)>(.*?)</\1>", _flatten, h, flags=re.IGNORECASE | re.DOTALL)
    h = re.sub(r"<p>\s*</p>", "", h, flags=re.IGNORECASE)
    return h


def _answer_block(pdf: FPDF, value: str) -> None:
    """Réponse rédigée du candidat, mise en forme conservée (gras, listes, tableaux…)."""
    if _is_empty_answer(value):
        _no_answer(pdf)
        return

    pdf.set_font("helvetica", "B", 9)
    pdf.set_text_color(46, 125, 50)
    pdf.set_x(pdf.l_margin + 4)
    pdf.cell(pdf.epw - 4, 6, "Reponse du candidat :", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)
    pdf.set_font("helvetica", "", 10)

    old_margin = pdf.l_margin
    pdf.set_left_margin(old_margin + 6)
    pdf.set_x(pdf.l_margin)
    start_page = pdf.page
    try:
        pdf.set_fill_color(255, 255, 255)
        pdf.set_draw_color(0, 0, 0)
        pdf.write_html(
            _html_for_fpdf(value), font_family="helvetica",
            li_prefix_color=(0, 0, 0), table_line_separators=True,
            warn_on_tags_not_matching=False,
        )
    except Exception:
        # HTML que fpdf2 ne sait pas rendre : texte brut, rien n'est perdu
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(pdf.epw, 6, sanitize_text(html_to_plain_text(value)), new_x="LMARGIN", new_y="NEXT")
    finally:
        pdf.set_left_margin(old_margin)
        pdf.set_x(old_margin)
    pdf.set_font("helvetica", "", 10)
    pdf.set_text_color(0, 0, 0)
    if pdf.page == start_page:
        pdf.ln(1)


def _answer_table(pdf: FPDF, q_id: str, headers: list, activities: list, get_answer) -> None:
    """Tableau à compléter (étude de cas "Travail à faire") avec les cellules saisies."""
    pdf.set_font("helvetica", "", 7)
    first_w = 2.2
    widths = [first_w] + [1] * (len(headers) - 1)
    with pdf.table(col_widths=widths, text_align="LEFT", line_height=4,
                   first_row_as_headings=True) as table:
        row = table.row()
        for h in headers:
            row.cell(sanitize_text(h))
        for ri, activity in enumerate(activities):
            row = table.row()
            row.cell(sanitize_text(activity))
            for ci in range(1, len(headers)):
                row.cell(sanitize_text(get_answer(f"{q_id}__r{ri}_c{ci}")))
    pdf.set_font("helvetica", "", 10)


async def generate_and_upload_candidate_pdf(candidate_info: dict, questions: list, answers: list, cheat_alerts: list) -> str:
    """
    Generates a PDF spanning the questions, candidate answers, and anti-cheat logs,
    then uploads it to GridFS and returns the /api/files/id URL.
    """
    pdf = PDF()
    pdf.alias_nb_pages()
    pdf.add_page()
    
    # Enable automatic page breaking
    pdf.set_auto_page_break(auto=True, margin=15)
    
    # ── 1. Candidate Info ──
    pdf.set_font("helvetica", "B", 12)
    pdf.cell(pdf.epw, 10, "Informations Candidat", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("helvetica", "", 10)
    
    # candidate_info should have ID and Certification
    c_id = sanitize_text(candidate_info.get("candidate_id", "Inconnu"))
    c_cert = sanitize_text(candidate_info.get("certification", "Non specifiee"))
    c_date = datetime.utcnow().strftime("%d/%m/%Y %H:%M")
    
    pdf.cell(pdf.epw, 8, f"ID Candidat : {c_id}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(pdf.epw, 8, f"Certification : {c_cert}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(pdf.epw, 8, f"Date de soumission : {c_date}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(5)
    
    # ── 2. Exam Answers ──
    pdf.set_font("helvetica", "B", 12)
    pdf.cell(pdf.epw, 10, "Réponses à l'Examen", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    
    # Réponses indexées par clé, telles qu'envoyées par la page candidat :
    #   "<qid>"                 → réponse directe (choix QCM ou HTML)
    #   "<qid>_justif"          → justification d'un QCM
    #   "<qid>_<part_id>"       → sous-question d'une question composée
    #   "<qid>__r<i>_c<j>"      → cellule du tableau à compléter
    ans_map: dict = {}
    for ans in (answers or []):
        ans_map[str(ans.get("question_id", ""))] = ans.get("answer", "")
    used_keys: set = set()

    def _get(key: str) -> str:
        used_keys.add(key)
        value = ans_map.get(key, "")
        return value if isinstance(value, str) else str(value or "")

    if not questions and not ans_map:
        pdf.set_font("helvetica", "I", 10)
        pdf.cell(pdf.epw, 10, "Aucune reponse soumise.", new_x="LMARGIN", new_y="NEXT")

    last_section = last_subsection = last_context = ""
    for i, q_data in enumerate(questions or [], 1):
        q_id    = q_data.get("id", "")
        q_type  = q_data.get("type", "open")
        parts   = q_data.get("parts", [])
        section    = q_data.get("section") or ""
        subsection = q_data.get("subsection") or ""
        context    = q_data.get("context") or ""

        # ── En-têtes de section / sous-section, comme dans le sujet ──────
        if section and section != last_section:
            _section_header(pdf, section)
            last_subsection = ""
        last_section = section
        if subsection and subsection != last_subsection:
            pdf.set_font("helvetica", "BI", 10)
            pdf.set_text_color(70, 70, 70)
            pdf.multi_cell(pdf.epw, 6, sanitize_text(subsection), new_x="LMARGIN", new_y="NEXT")
            pdf.ln(2)
        last_subsection = subsection

        # ── Énoncé de l'étude de cas, une fois avant ses questions ────────
        if context and context != last_context:
            pdf.set_font("helvetica", "BU", 11)
            pdf.set_text_color(26, 35, 126)
            pdf.multi_cell(pdf.epw, 6, sanitize_text(context.split("\n")[0]), new_x="LMARGIN", new_y="NEXT")
            pdf.set_font("helvetica", "I", 10)
            pdf.set_text_color(60, 60, 60)
            pdf.multi_cell(pdf.epw, 5, sanitize_text("\n".join(context.split("\n")[1:])), new_x="LMARGIN", new_y="NEXT")
            pdf.ln(3)
        last_context = context

        # ── Numéro + texte de la question ────────────────────────────────
        pdf.set_font("helvetica", "B", 10)
        pdf.set_text_color(26, 35, 126)
        pdf.multi_cell(pdf.epw, 6, f"{q_data.get('number') or i}. " + sanitize_text(q_data.get("text", "")), new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(0, 0, 0)
        pdf.ln(1)

        table_headers    = q_data.get("table_headers") or []
        table_activities = q_data.get("table_activities") or []

        if q_type == "qcm" and q_data.get("options"):
            # Une ou plusieurs propositions cochées, séparées par un retour à la ligne
            raw_choice = _get(q_id)
            chosen = [c for c in raw_choice.split("\n") if c]
            for opt in q_data["options"]:
                _checkbox_line(pdf, sanitize_text(opt), checked=(opt in chosen))
            unknown = [c for c in chosen if c not in q_data["options"]]
            if unknown:
                _answer_block(pdf, "<br>".join(unknown))
            elif not chosen:
                _no_answer(pdf)
            if q_data.get("has_justification"):
                pdf.set_font("helvetica", "BIU", 9)
                pdf.set_text_color(90, 90, 90)
                pdf.cell(pdf.epw, 6, "Justifiez votre/vos choix :", new_x="LMARGIN", new_y="NEXT")
                _answer_block(pdf, _get(f"{q_id}_justif"))

        elif q_type == "compound" and parts:
            for part in parts:
                part_value = _get(f"{q_id}_{part.get('id', '')}")
                pdf.set_font("helvetica", "B", 9)
                pdf.set_text_color(70, 70, 70)
                pdf.multi_cell(pdf.epw, 6, sanitize_text(part.get("label", "")), new_x="LMARGIN", new_y="NEXT")
                if part.get("type") == "vraifaux":
                    pdf.set_x(pdf.l_margin + 4)
                    _inline_checkbox(pdf, "Vrai", part_value == "Vrai")
                    _inline_checkbox(pdf, "Faux", part_value == "Faux")
                    pdf.ln(7)
                    if part_value not in ("Vrai", "Faux"):
                        _no_answer(pdf)
                else:
                    _answer_block(pdf, part_value)
                pdf.ln(1)

        elif table_headers and table_activities:
            _answer_table(pdf, q_id, table_headers, table_activities, _get)

        else:
            _answer_block(pdf, _get(q_id))

        pdf.ln(5)

    # ── Réponses sans question correspondante (mode copie libre, question
    #    supprimée…) : on les affiche quand même pour ne rien perdre ──────
    leftovers = [k for k in ans_map if k not in used_keys and str(ans_map[k] or "").strip() not in ("", "<p></p>")]
    if leftovers:
        if questions:
            _section_header(pdf, "Autres reponses")
        for n, key in enumerate(leftovers, 1):
            label = key.replace("question_", "Question ").replace("free_", "Question ")
            if label.startswith("Question ") and label[9:].isdigit() and key.startswith("free_"):
                label = f"Question {int(label[9:]) + 1}"
            pdf.set_font("helvetica", "B", 10)
            pdf.set_text_color(26, 35, 126)
            pdf.multi_cell(pdf.epw, 6, sanitize_text(label if label.startswith("Question") else f"Reponse {n}"), new_x="LMARGIN", new_y="NEXT")
            _answer_block(pdf, str(ans_map[key]))
            pdf.ln(4)

    # Save to temp file
    ext = ".pdf"
    unique_filename = f"copie_{c_id}_{datetime.utcnow().strftime('%Y%m%d%H%M%S')}{ext}"
    
    with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as temp_file:
        pdf.output(temp_file.name)
        temp_path = temp_file.name
        
    try:
        # Upload to GridFS
        fs = get_fs()
        with open(temp_path, "rb") as f:
            content = f.read()
            
        file_id = await fs.upload_from_stream(
            unique_filename,
            content,
            metadata={"content_type": "application/pdf", "original_name": unique_filename}
        )
        
        return f"/api/files/{str(file_id)}"
    except Exception as e:
        print(f"Error uploading PDF: {e}")
        return ""
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)
