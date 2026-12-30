"""
email_service.py — Envoi d'emails via l'API Brevo (ex-Sendinblue).
Toutes les fonctions sont synchrones et peuvent être appelées
via FastAPI background_tasks.add_task() sans problème.
"""

import httpx
import os
from html import escape
from dotenv import load_dotenv

load_dotenv()

# ── Configuration Brevo ──────────────────────────────────────────────────────
BREVO_API_KEY     : str = os.getenv("BREVO_API_KEY", "")
BREVO_API_URL     : str = "https://api.brevo.com/v3/smtp/email"
BREVO_SENDER_NAME : str = os.getenv("BREVO_SENDER_NAME", "IRISQ Certification")
BREVO_SENDER_EMAIL: str = os.getenv("BREVO_SENDER_EMAIL", "")

# ── Destinataires fixes ──────────────────────────────────────────────────────
RH_EMAIL        = os.getenv("RH_EMAIL", "")
EVALUATOR_EMAIL = os.getenv("EVALUATOR_EMAIL", "")
RH_EMAILS: list[str] = [e.strip() for e in RH_EMAIL.split(",") if e.strip()]

# ── Destinataires notifications examen ───────────────────────────────────────
EXAM_NOTIFICATION_EMAILS: list[str] = [
    "agnideobed.assogba@irisq.sn",
    "ak.mahrez@gmail.com",
]

# ── URL du frontend ──────────────────────────────────────────────────────────
# En local  : FRONTEND_URL=http://localhost:3000  (dans .env)
# En prod   : FRONTEND_URL=https://www.irisq-certifications.online  (Render dashboard)
FRONTEND_URL: str = os.getenv("FRONTEND_URL", "http://localhost:3000").rstrip("/")


# ────────────────────────────────────────────────────────────────────────────
# Fonctions de base
# ────────────────────────────────────────────────────────────────────────────

def send_email(to_email: str, subject: str, html_body: str) -> bool:
    """Envoie un email via l'API Brevo. Retourne True si succès."""
    if not BREVO_API_KEY:
        print(f"[EMAIL] BREVO_API_KEY non configuré — email ignoré vers {to_email}")
        return False
    if not BREVO_SENDER_EMAIL:
        print(f"[EMAIL] BREVO_SENDER_EMAIL non configuré — email ignoré vers {to_email}")
        return False

    payload = {
        "sender": {"name": BREVO_SENDER_NAME, "email": BREVO_SENDER_EMAIL},
        "to": [{"email": to_email}],
        "subject": subject,
        "htmlContent": html_body,
    }
    headers = {
        "api-key": BREVO_API_KEY,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    try:
        response = httpx.post(BREVO_API_URL, json=payload, headers=headers, timeout=15)
        if response.status_code in (200, 201):
            print(f"[EMAIL] OK Envoye a {to_email} - sujet : {subject}")
            return True
        else:
            print(f"[EMAIL] ERREUR Brevo ({response.status_code}) vers {to_email}: {response.text}")
            return False
    except Exception as exc:
        print(f"[EMAIL] EXCEPTION lors de l'envoi a {to_email}: {exc}")
        return False


def send_email_multi(to_emails: list[str], subject: str, html_body: str) -> bool:
    """Envoie le même email à plusieurs destinataires (un appel API par adresse)."""
    success = True
    for addr in to_emails:
        if not send_email(addr, subject, html_body):
            success = False
    return success


# ────────────────────────────────────────────────────────────────────────────
# Notifications métier
# ────────────────────────────────────────────────────────────────────────────

def notify_rh_new_submission(candidate_id: str, candidate_name: str, certification: str):
    """Notifie l'équipe RH qu'une nouvelle candidature a été soumise."""
    subject = f"Nouvelle candidature — {candidate_id} — {certification}"
    html_body = f"""
    <div style="font-family: 'Segoe UI', Arial, sans-serif; max-width: 600px; margin: 0 auto; background: #f8fafc; padding: 32px;">
        <div style="background: white; border-radius: 16px; padding: 32px; border: 1px solid #e2e8f0; box-shadow: 0 1px 3px rgba(0,0,0,0.05);">
            <div style="text-align: center; margin-bottom: 24px;">
                <div style="display: inline-block; background: #0f172a; color: white; font-weight: bold; padding: 8px 16px; border-radius: 8px; font-size: 14px; letter-spacing: 0.5px;">
                    IRISQ CERTIFICATION
                </div>
            </div>

            <h2 style="color: #0f172a; font-size: 20px; margin-bottom: 8px; text-align: center;">
                Nouvelle candidature reçue
            </h2>
            <p style="color: #64748b; text-align: center; font-size: 14px; margin-bottom: 24px;">
                Un candidat vient de soumettre sa demande de certification.
            </p>

            <div style="background: #f1f5f9; border-radius: 12px; padding: 20px; margin-bottom: 24px;">
                <table style="width: 100%; font-size: 14px; border-collapse: collapse;">
                    <tr>
                        <td style="padding: 8px 0; color: #64748b; font-weight: 600;">ID Candidat</td>
                        <td style="padding: 8px 0; color: #0f172a; font-weight: 700; font-family: monospace; text-align: right;">{candidate_id}</td>
                    </tr>
                    <tr>
                        <td style="padding: 8px 0; color: #64748b; font-weight: 600; border-top: 1px solid #e2e8f0;">Nom</td>
                        <td style="padding: 8px 0; color: #0f172a; text-align: right; border-top: 1px solid #e2e8f0;">{candidate_name}</td>
                    </tr>
                    <tr>
                        <td style="padding: 8px 0; color: #64748b; font-weight: 600; border-top: 1px solid #e2e8f0;">Certification</td>
                        <td style="padding: 8px 0; color: #0f172a; text-align: right; border-top: 1px solid #e2e8f0;">{certification}</td>
                    </tr>
                </table>
            </div>

            <div style="text-align: center;">
                <a href="{FRONTEND_URL}/dashboard" style="display: inline-block; background: #0f172a; color: white; padding: 12px 28px; border-radius: 10px; text-decoration: none; font-size: 14px; font-weight: 600;">
                    Voir sur le Dashboard RH
                </a>
            </div>
        </div>

        <p style="text-align: center; color: #94a3b8; font-size: 12px; margin-top: 24px;">
            Cet email a été envoyé automatiquement par IRISQ Certification.
        </p>
    </div>
    """
    send_email_multi(RH_EMAILS, subject, html_body)


def notify_candidate_submission_received(
    to_email: str,
    candidate_name: str,
    public_id: str,
    certifications,        # str ou List[str]
    default_password: str = "",
):
    """Notifie le candidat que sa (ses) candidature(s) a bien été reçue.

    `certifications` accepte soit une chaîne (rétro-compatibilité) soit une
    liste de certifications (cas multi-formations → un seul email récapitulatif).
    """
    # Normaliser en liste
    if isinstance(certifications, str):
        cert_list: list = [certifications]
    else:
        cert_list = list(certifications) if certifications else []

    multi = len(cert_list) > 1

    # Sujet
    if multi:
        subject = f"Vos candidatures ont été envoyées — {len(cert_list)} formations"
    else:
        subject = f"Votre candidature a été envoyée — {cert_list[0] if cert_list else ''}"

    # Bloc certifications (liste ou texte simple)
    if multi:
        items_html = "".join(
            f'<li style="margin-bottom: 6px; color: #1a237e; font-weight: 700;">{c}</li>'
            for c in cert_list
        )
        cert_block = f"""
            <p style="color: #475569; font-size: 14px; line-height: 1.7; text-align: center; margin: 0 0 16px 0;">
                Bonjour <strong>{candidate_name}</strong>,<br>
                vos candidatures pour les <strong>{len(cert_list)} formations</strong> suivantes ont bien été reçues.
            </p>
            <ul style="list-style: none; padding: 12px 20px; margin: 0 0 20px 0; background: #f0f4ff; border-radius: 10px; border-left: 4px solid #1a237e;">
                {items_html}
            </ul>
            <p style="color: #64748b; font-size: 13px; text-align: center; margin: 0 0 28px 0;">
                Un seul identifiant vous permet de suivre l&apos;ensemble de vos dossiers.
            </p>
        """
    else:
        cert_name = cert_list[0] if cert_list else ""
        cert_block = f"""
            <p style="color: #475569; font-size: 14px; line-height: 1.7; text-align: center; margin: 0 0 28px 0;">
                Bonjour <strong>{candidate_name}</strong>,<br>
                votre candidature pour <strong>{cert_name}</strong> a bien été reçue.<br>
                Pour suivre l&apos;évolution de votre dossier, connectez-vous à votre espace candidat.
            </p>
        """

    html_body = f"""
    <div style="font-family: 'Segoe UI', Arial, sans-serif; max-width: 560px; margin: 0 auto; background: #f4f6f9; padding: 32px 16px;">

        <div style="text-align: center; margin-bottom: 28px;">
            <img src="{FRONTEND_URL}/logo.png" alt="IRISQ" width="72" height="72"
                 style="border-radius: 50%; border: 3px solid #2e7d32; padding: 4px; background: white;" />
            <div style="color: #1a237e; font-weight: 800; font-size: 12px; letter-spacing: 0.25em; text-transform: uppercase; margin-top: 8px;">
                IRISQ-CERTIFICATION
            </div>
        </div>

        <div style="background: white; border-radius: 16px; padding: 32px; border: 1px solid #e2e8f0; box-shadow: 0 2px 8px rgba(0,0,0,0.06);">

            <h2 style="color: #1a237e; font-size: 20px; font-weight: 800; text-align: center; margin: 0 0 16px 0;">
                {'Candidatures envoyées' if multi else 'Candidature envoyée'}
            </h2>

            {cert_block}

            <div style="height: 1px; background: #e2e8f0; margin-bottom: 24px;"></div>

            <p style="color: #1a237e; font-size: 13px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.08em; margin: 0 0 12px 0;">
                Vos informations de connexion
            </p>
            <table style="width: 100%; font-size: 14px; border-collapse: collapse; background: #f8fafc; border-radius: 10px; overflow: hidden;">
                <tr>
                    <td style="padding: 12px 16px; color: #64748b; font-weight: 600; border-bottom: 1px solid #e2e8f0;">Identifiant</td>
                    <td style="padding: 12px 16px; color: #1a237e; font-weight: 700; font-family: monospace; text-align: right; border-bottom: 1px solid #e2e8f0;">{public_id}</td>
                </tr>
                <tr>
                    <td style="padding: 12px 16px; color: #64748b; font-weight: 600;">Mot de passe</td>
                    <td style="padding: 12px 16px; color: #1a237e; font-weight: 700; font-family: monospace; text-align: right;">{default_password}</td>
                </tr>
            </table>

            <div style="text-align: center; margin-top: 28px;">
                <a href="{FRONTEND_URL}/candidat/login"
                   style="display: inline-block; background: #1a237e; color: white; padding: 13px 36px; border-radius: 10px; text-decoration: none; font-size: 14px; font-weight: 700; letter-spacing: 0.03em;">
                    Accéder à mon espace
                </a>
            </div>
        </div>

        <p style="text-align: center; color: #94a3b8; font-size: 12px; margin-top: 20px;">
            © IRISQ — Institut des Risques &amp; de la Qualité
        </p>
    </div>
    """
    return send_email(to_email, subject, html_body)


def notify_candidate_status_update(to_email: str, public_id: str, status: str, certification: str, reason: str = None):
    """Notifie le candidat d'une mise à jour du statut de sa candidature."""
    status_text  = "Approuvée" if status == "approved" else "Refusée"
    status_color = "#10b981"   if status == "approved" else "#ef4444"
    subject      = f"Mise à jour de votre candidature — {public_id}"

    reason_block = ""
    if status == "rejected" and reason and reason.strip():
        reason_block = f"""
            <div style="background: #fff5f5; border-left: 4px solid #ef4444; padding: 16px; margin-bottom: 24px; border-radius: 0 8px 8px 0;">
                <p style="color: #991b1b; font-size: 14px; margin: 0 0 4px 0; font-weight: 700;">Motif du refus</p>
                <p style="color: #991b1b; font-size: 14px; margin: 0; line-height: 1.6; white-space: pre-line;">{reason.strip()}</p>
            </div>
        """

    login_button = "" if status == "rejected" else (
        f'<div style="text-align: center; margin-top: 8px;">'
        f'<a href="{FRONTEND_URL}/candidat/login"'
        f' style="display: inline-block; background: #1a237e; color: white; padding: 13px 36px;'
        f' border-radius: 10px; text-decoration: none; font-size: 14px; font-weight: 700; letter-spacing: 0.03em;">'
        f'Accéder à mon espace candidat'
        f'</a></div>'
    )

    html_body = f"""
    <div style="font-family: 'Segoe UI', Arial, sans-serif; max-width: 600px; margin: 0 auto; background: #f8fafc; padding: 32px;">
        <div style="background: white; border-radius: 16px; padding: 32px; border: 1px solid #e2e8f0; box-shadow: 0 1px 3px rgba(0,0,0,0.05);">
            <div style="text-align: center; margin-bottom: 24px;">
                <div style="display: inline-block; background: #0f172a; color: white; font-weight: bold; padding: 8px 16px; border-radius: 8px; font-size: 14px; letter-spacing: 0.5px;">
                    IRISQ CERTIFICATION
                </div>
            </div>

            <h2 style="color: #0f172a; font-size: 20px; margin-bottom: 8px; text-align: center;">
                Suivi de votre dossier
            </h2>
            <p style="color: #64748b; text-align: center; font-size: 14px; margin-bottom: 24px;">
                Une décision a été prise concernant votre demande de certification.
            </p>

            <div style="background: #f1f5f9; border-radius: 12px; padding: 20px; margin-bottom: 24px;">
                <table style="width: 100%; font-size: 14px; border-collapse: collapse;">
                    <tr>
                        <td style="padding: 8px 0; color: #64748b; font-weight: 600;">ID Public</td>
                        <td style="padding: 8px 0; color: #0f172a; font-weight: 700; font-family: monospace; text-align: right;">{public_id}</td>
                    </tr>
                    <tr>
                        <td style="padding: 8px 0; color: #64748b; font-weight: 600; border-top: 1px solid #e2e8f0;">Certification</td>
                        <td style="padding: 8px 0; color: #0f172a; text-align: right; border-top: 1px solid #e2e8f0;">{certification}</td>
                    </tr>
                    <tr>
                        <td style="padding: 8px 0; color: #64748b; font-weight: 600; border-top: 1px solid #e2e8f0;">Statut</td>
                        <td style="padding: 8px 0; color: {status_color}; font-weight: 700; text-align: right; border-top: 1px solid #e2e8f0; text-transform: uppercase;">
                            {status_text}
                        </td>
                    </tr>
                </table>
            </div>

            {reason_block}

            <p style="color: #475569; font-size: 14px; line-height: 1.6; margin-bottom: 24px;">
                {"Félicitations ! Votre dossier a été validé par notre équipe RH. Votre candidature est maintenant transmise au jury pour évaluation technique." if status == "approved" else "Nous avons le regret de vous informer que votre dossier n'a pas été retenu après examen par notre équipe RH. Conformément à cette décision, l'accès à votre espace candidat a été désactivé."}
            </p>

            <div style="background: #fff8f1; border-left: 4px solid #f97316; padding: 16px; margin-bottom: 24px; border-radius: 0 8px 8px 0;">
                <p style="color: #9a3412; font-size: 14px; margin: 0; font-weight: 500;">
                    <strong>⚠️ IMPORTANT :</strong> Veuillez conserver précieusement votre <strong>ID Public ({public_id})</strong>. Il vous sera indispensable pour la suite de votre évaluation.
                </p>
            </div>

            {login_button}
        </div>

        <p style="text-align: center; color: #94a3b8; font-size: 12px; margin-top: 24px;">
            Cet email a été envoyé automatiquement par IRISQ Certification.
        </p>
    </div>
    """
    send_email(to_email, subject, html_body)


def notify_candidate_exam_link(to_email: str, public_id: str, candidate_name: str, certification: str, candidat_link: str, deadline: str = None):
    """Notifie le candidat que son examen technique est disponible."""
    subject = f"Convocation à l'Examen Technique — {certification}"

    deadline_block = ""
    if deadline:
        # Formater la date en français si possible
        try:
            from datetime import datetime as _dt
            d = _dt.strptime(deadline, "%Y-%m-%d")
            deadline_fr = d.strftime("%d/%m/%Y")
        except Exception:
            deadline_fr = deadline
        deadline_block = f"""
            <tr>
                <td style="padding: 8px 0; color: #64748b; font-weight: 600; border-top: 1px solid #e2e8f0;">Date limite de dépôt</td>
                <td style="padding: 8px 0; color: #c62828; text-align: right; border-top: 1px solid #e2e8f0; font-weight: 700;">{deadline_fr}</td>
            </tr>
        """

    html_body = f"""
    <div style="font-family: 'Segoe UI', Arial, sans-serif; max-width: 560px; margin: 0 auto; background: #f4f6f9; padding: 32px 16px;">

        <div style="text-align: center; margin-bottom: 28px;">
            <div style="color: #1a237e; font-weight: 800; font-size: 12px; letter-spacing: 0.25em; text-transform: uppercase;">
                IRISQ-CERTIFICATION
            </div>
        </div>

        <div style="background: white; border-radius: 16px; padding: 32px; border: 1px solid #e2e8f0; box-shadow: 0 2px 8px rgba(0,0,0,0.06);">

            <h2 style="color: #1a237e; font-size: 20px; font-weight: 800; text-align: center; margin: 0 0 12px 0;">
                Convocation d'Examen
            </h2>
            <p style="color: #475569; font-size: 14px; line-height: 1.7; text-align: center; margin: 0 0 24px 0;">
                Bonjour <strong>{candidate_name}</strong>,<br>
                votre épreuve technique pour la certification <strong>{certification}</strong> a été programmée.<br>
                Connectez-vous à votre espace candidat pour consulter les détails et passer l'examen.
            </p>

            <div style="background: #f8fafc; border-radius: 12px; padding: 20px; margin-bottom: 24px; border: 1px solid #e2e8f0;">
                <table style="width: 100%; font-size: 14px; border-collapse: collapse;">
                    <tr>
                        <td style="padding: 8px 0; color: #64748b; font-weight: 600;">ID Public</td>
                        <td style="padding: 8px 0; color: #1a237e; font-weight: 700; font-family: monospace; text-align: right;">{public_id}</td>
                    </tr>
                    <tr>
                        <td style="padding: 8px 0; color: #64748b; font-weight: 600; border-top: 1px solid #e2e8f0;">Certification</td>
                        <td style="padding: 8px 0; color: #0f172a; text-align: right; border-top: 1px solid #e2e8f0; font-weight: 700;">{certification}</td>
                    </tr>
                    {deadline_block}
                </table>
            </div>

            <div style="background: #fff8e1; border-left: 4px solid #f59e0b; padding: 16px; margin-bottom: 24px; border-radius: 0 8px 8px 0;">
                <p style="color: #92400e; font-size: 14px; margin: 0; font-weight: 600;">
                    Vous pouvez passer l'examen à votre convenance depuis votre espace candidat,
                    avant la date limite indiquée ci-dessus.
                </p>
            </div>

            <div style="background: #fff1f2; border-left: 4px solid #e11d48; padding: 16px; margin-bottom: 24px; border-radius: 0 8px 8px 0;">
                <h3 style="color: #be123c; font-size: 14px; margin: 0 0 8px 0; font-weight: bold;">Règles de l'examen :</h3>
                <ul style="color: #9f1239; font-size: 13px; margin: 0; padding-left: 20px; line-height: 1.8;">
                    <li>L'examen se déroule en plein écran obligatoirement.</li>
                    <li>Toute sortie du plein écran ou changement d'onglet sera détecté.</li>
                    <li>Le compte à rebours ne peut pas être mis en pause.</li>
                </ul>
            </div>

            <div style="text-align: center; margin-bottom: 16px;">
                <a href="{candidat_link}" style="display: inline-block; background: #1a237e; color: white; padding: 13px 36px; border-radius: 10px; text-decoration: none; font-size: 14px; font-weight: 700; letter-spacing: 0.03em;">
                    Accéder à mon espace candidat
                </a>
            </div>

            <p style="text-align: center; color: #94a3b8; font-size: 12px; margin-top: 16px;">
                Connectez-vous avec votre <strong>ID Public ({public_id})</strong> et votre mot de passe.
            </p>
        </div>

        <p style="text-align: center; color: #94a3b8; font-size: 12px; margin-top: 20px;">
            © IRISQ — Institut des Risques &amp; de la Qualité
        </p>
    </div>
    """
    send_email(to_email, subject, html_body)


def notify_examiner_assignment(to_email: str, candidate_id: str, certification: str):
    """Notifie un examinateur qu'une nouvelle copie lui a été assignée."""
    subject = f"Nouvelle Copie à Corriger — {candidate_id}"

    html_body = f"""
    <div style="font-family: 'Segoe UI', Arial, sans-serif; max-width: 600px; margin: 0 auto; background: #f8fafc; padding: 32px;">
        <div style="background: white; border-radius: 16px; padding: 32px; border: 1px solid #e2e8f0; box-shadow: 0 1px 3px rgba(0,0,0,0.05);">
            <div style="text-align: center; margin-bottom: 24px;">
                <div style="display: inline-block; background: #1a237e; color: white; font-weight: bold; padding: 8px 16px; border-radius: 8px; font-size: 14px; letter-spacing: 0.5px;">
                    IRISQ CORRECTIONS
                </div>
            </div>

            <h2 style="color: #0f172a; font-size: 20px; margin-bottom: 8px; text-align: center;">
                Nouvelle Assignation
            </h2>
            <p style="color: #64748b; text-align: center; font-size: 14px; margin-bottom: 24px;">
                Bonjour, une nouvelle copie d'examen vous a été assignée pour correction.
            </p>

            <div style="background: #e8eaf6; border-radius: 12px; padding: 20px; margin-bottom: 24px; border: 1px solid #c5cae9;">
                <table style="width: 100%; font-size: 14px; border-collapse: collapse;">
                    <tr>
                        <td style="padding: 8px 0; color: #1a237e; font-weight: 600;">ID Candidat</td>
                        <td style="padding: 8px 0; color: #0f172a; font-weight: 700; font-family: monospace; text-align: right;">{candidate_id}</td>
                    </tr>
                    <tr>
                        <td style="padding: 8px 0; color: #1a237e; font-weight: 600; border-top: 1px solid #c5cae9;">Certification</td>
                        <td style="padding: 8px 0; color: #0f172a; text-align: right; border-top: 1px solid #c5cae9; font-weight: bold;">{certification}</td>
                    </tr>
                </table>
            </div>

            <div style="text-align: center; margin-bottom: 16px;">
                <a href="{FRONTEND_URL}/evaluateur/corrections" style="display: inline-block; background: #1a237e; color: white; padding: 14px 32px; border-radius: 10px; text-decoration: none; font-size: 16px; font-weight: 600; box-shadow: 0 4px 6px -1px rgba(26, 35, 126, 0.2);">
                    Accéder à mon Espace Corrections
                </a>
            </div>

            <p style="text-align: center; color: #94a3b8; font-size: 12px; margin-top: 32px; padding-top: 24px; border-top: 1px solid #f1f5f9;">
                Cet email a été envoyé automatiquement par le portail d'évaluation IRISQ.
            </p>
        </div>
    </div>
    """
    send_email(to_email, subject, html_body)


def notify_candidate_document_issue(to_email: str, candidate_name: str, public_id: str, certification: str, document_name: str, message: str = ""):
    """Demande au candidat de renvoyer un document refusé lors de la validation."""
    subject = f"Document à renvoyer — {document_name} — {public_id}"
    safe_message = (message or "").strip()
    extra_block = ""
    if safe_message:
        extra_block = f"""
            <div style="background: #fff8f1; border-left: 4px solid #f97316; padding: 16px; margin-bottom: 24px; border-radius: 0 8px 8px 0;">
                <p style="color: #9a3412; font-size: 14px; margin: 0 0 4px 0; font-weight: 600;">Message de l'équipe RH :</p>
                <p style="color: #9a3412; font-size: 14px; margin: 0; white-space: pre-line;">{safe_message}</p>
            </div>
        """

    html_body = f"""
    <div style="font-family: 'Segoe UI', Arial, sans-serif; max-width: 600px; margin: 0 auto; background: #f8fafc; padding: 32px;">
        <div style="background: white; border-radius: 16px; padding: 32px; border: 1px solid #e2e8f0; box-shadow: 0 1px 3px rgba(0,0,0,0.05);">
            <div style="text-align: center; margin-bottom: 24px;">
                <div style="display: inline-block; background: #0f172a; color: white; font-weight: bold; padding: 8px 16px; border-radius: 8px; font-size: 14px; letter-spacing: 0.5px;">
                    IRISQ CERTIFICATION
                </div>
            </div>

            <h2 style="color: #0f172a; font-size: 20px; margin-bottom: 8px; text-align: center;">
                Document à renvoyer
            </h2>
            <p style="color: #64748b; text-align: center; font-size: 14px; margin-bottom: 24px;">
                Bonjour {candidate_name}, l'un des documents de votre dossier n'est pas conforme et doit être renvoyé.
            </p>

            <div style="background: #f1f5f9; border-radius: 12px; padding: 20px; margin-bottom: 24px;">
                <table style="width: 100%; font-size: 14px; border-collapse: collapse;">
                    <tr>
                        <td style="padding: 8px 0; color: #64748b; font-weight: 600;">ID Public</td>
                        <td style="padding: 8px 0; color: #0f172a; font-weight: 700; font-family: monospace; text-align: right;">{public_id}</td>
                    </tr>
                    <tr>
                        <td style="padding: 8px 0; color: #64748b; font-weight: 600; border-top: 1px solid #e2e8f0;">Certification</td>
                        <td style="padding: 8px 0; color: #0f172a; text-align: right; border-top: 1px solid #e2e8f0;">{certification}</td>
                    </tr>
                    <tr>
                        <td style="padding: 8px 0; color: #64748b; font-weight: 600; border-top: 1px solid #e2e8f0;">Document concerné</td>
                        <td style="padding: 8px 0; color: #dc2626; text-align: right; border-top: 1px solid #e2e8f0; font-weight: 700;">{document_name}</td>
                    </tr>
                </table>
            </div>

            {extra_block}

            <p style="color: #475569; font-size: 14px; line-height: 1.6; margin-bottom: 24px;">
                Merci de bien vouloir renvoyer ce document corrigé depuis votre espace candidat, rubrique <strong>Documents</strong>.
                Votre candidature restera en attente tant que le document ne sera pas validé.
            </p>

            <div style="text-align: center;">
                <a href="{FRONTEND_URL}/candidat/login" style="display: inline-block; background: #1a237e; color: white; padding: 13px 36px; border-radius: 10px; text-decoration: none; font-size: 14px; font-weight: 700; letter-spacing: 0.03em;">
                    Accéder à mon espace candidat
                </a>
            </div>
        </div>

        <p style="text-align: center; color: #94a3b8; font-size: 12px; margin-top: 24px;">
            Cet email a été envoyé automatiquement par IRISQ Certification.
        </p>
    </div>
    """
    send_email(to_email, subject, html_body)


def notify_admin_password_reset(to_email: str, admin_name: str, new_password: str):
    """Envoie un mot de passe temporaire à un administrateur après une demande de réinitialisation."""
    subject = "Réinitialisation de votre mot de passe administrateur — IRISQ"
    html_body = f"""
    <div style="font-family: 'Segoe UI', Arial, sans-serif; max-width: 560px; margin: 0 auto; background: #f4f6f9; padding: 32px 16px;">
        <div style="text-align: center; margin-bottom: 28px;">
            <div style="color: #1a237e; font-weight: 800; font-size: 13px; letter-spacing: 0.25em; text-transform: uppercase;">
                IRISQ-CERTIFICATION
            </div>
        </div>
        <div style="background: white; border-radius: 16px; padding: 32px; border: 1px solid #e2e8f0; box-shadow: 0 2px 8px rgba(0,0,0,0.06);">
            <h2 style="color: #1a237e; font-size: 20px; font-weight: 800; text-align: center; margin: 0 0 8px 0;">
                Réinitialisation du mot de passe
            </h2>
            <p style="color: #475569; font-size: 14px; text-align: center; margin: 0 0 28px 0;">
                Bonjour <strong>{admin_name}</strong>, voici votre mot de passe provisoire pour accéder au tableau de bord administrateur.
            </p>
            <div style="background: #eef2ff; border-radius: 10px; padding: 20px; margin-bottom: 24px;">
                <table style="width: 100%; font-size: 14px; border-collapse: collapse; background: white; border-radius: 8px; overflow: hidden;">
                    <tr>
                        <td style="padding: 12px 16px; color: #64748b; font-weight: 600; border-bottom: 1px solid #e2e8f0;">Email</td>
                        <td style="padding: 12px 16px; color: #1a237e; font-weight: 700; font-family: monospace; text-align: right; border-bottom: 1px solid #e2e8f0;">{to_email}</td>
                    </tr>
                    <tr>
                        <td style="padding: 12px 16px; color: #64748b; font-weight: 600;">Mot de passe provisoire</td>
                        <td style="padding: 12px 16px; color: #1a237e; font-weight: 700; font-family: monospace; font-size: 16px; text-align: right;">{new_password}</td>
                    </tr>
                </table>
                <p style="color: #64748b; font-size: 12px; margin: 12px 0 0 0; line-height: 1.5;">
                    Connectez-vous avec ce mot de passe et changez-le immédiatement après votre prochaine connexion.
                </p>
            </div>
            <div style="text-align: center; margin-bottom: 20px;">
                <a href="{FRONTEND_URL}/login" style="display: inline-block; background: #1a237e; color: white; padding: 13px 36px; border-radius: 10px; text-decoration: none; font-size: 14px; font-weight: 700;">
                    Accéder au tableau de bord
                </a>
            </div>
            <div style="background: #fff8f1; border-left: 4px solid #f97316; padding: 14px; border-radius: 0 8px 8px 0;">
                <p style="color: #9a3412; font-size: 13px; margin: 0; line-height: 1.5;">
                    Si vous n'êtes pas à l'origine de cette demande, contactez immédiatement l'administrateur système.
                </p>
            </div>
        </div>
        <p style="text-align: center; color: #94a3b8; font-size: 12px; margin-top: 20px;">
            © IRISQ — Institut des Risques &amp; de la Qualité
        </p>
    </div>
    """
    send_email(to_email, subject, html_body)


def notify_correcteur_assignment(to_email: str, full_name: str, password: str, candidate_count: int):
    """Envoie les identifiants de connexion au correcteur lors de sa première assignation."""
    subject = "Vos accès correcteur — IRISQ Certification"
    html_body = f"""
    <div style="font-family:'Segoe UI',Arial,sans-serif;max-width:560px;margin:0 auto;background:#f4f6f9;padding:32px 16px;">
        <div style="text-align:center;margin-bottom:28px;">
            <img src="{FRONTEND_URL}/logo.png" alt="IRISQ" width="64" height="64"
                 style="border-radius:50%;border:3px solid #2e7d32;padding:4px;background:white;"/>
            <div style="color:#1a237e;font-weight:800;font-size:12px;letter-spacing:0.25em;text-transform:uppercase;margin-top:8px;">
                IRISQ-CERTIFICATION
            </div>
        </div>
        <div style="background:white;border-radius:16px;padding:32px;border:1px solid #e2e8f0;box-shadow:0 2px 8px rgba(0,0,0,.06);">
            <h2 style="color:#1a237e;font-size:20px;font-weight:800;text-align:center;margin:0 0 8px;">
                Assignation de copies
            </h2>
            <p style="color:#475569;font-size:14px;line-height:1.7;text-align:center;margin:0 0 24px;">
                Bonjour <strong>{full_name}</strong>,<br>
                <strong>{candidate_count} copie(s)</strong> vous ont été assignées pour correction.<br>
                Veuillez vous connecter pour accéder à votre espace de correction.
            </p>
            <div style="height:1px;background:#e2e8f0;margin-bottom:24px;"></div>
            <p style="color:#1a237e;font-size:13px;font-weight:700;text-transform:uppercase;letter-spacing:.08em;margin:0 0 12px;">
                Vos identifiants de connexion
            </p>
            <table style="width:100%;font-size:14px;border-collapse:collapse;background:#f8fafc;border-radius:10px;overflow:hidden;">
                <tr>
                    <td style="padding:12px 16px;color:#64748b;font-weight:600;border-bottom:1px solid #e2e8f0;">Email</td>
                    <td style="padding:12px 16px;color:#1a237e;font-weight:700;font-family:monospace;text-align:right;border-bottom:1px solid #e2e8f0;">{to_email}</td>
                </tr>
                <tr>
                    <td style="padding:12px 16px;color:#64748b;font-weight:600;">Mot de passe</td>
                    <td style="padding:12px 16px;color:#1a237e;font-weight:700;font-family:monospace;font-size:16px;text-align:right;">{password}</td>
                </tr>
            </table>
            <div style="text-align:center;margin-top:28px;">
                <a href="{FRONTEND_URL}/login"
                   style="display:inline-block;background:#1a237e;color:white;padding:13px 36px;border-radius:10px;text-decoration:none;font-size:14px;font-weight:700;letter-spacing:.03em;">
                    Accéder à mon espace correcteur
                </a>
            </div>
            <div style="background:#fff8f1;border-left:4px solid #f97316;padding:14px;border-radius:0 8px 8px 0;margin-top:24px;">
                <p style="color:#9a3412;font-size:13px;margin:0;line-height:1.5;">
                    Ces identifiants sont strictement personnels. Ne les partagez avec personne.
                </p>
            </div>
        </div>
        <p style="text-align:center;color:#94a3b8;font-size:12px;margin-top:20px;">
            © IRISQ — Institut des Risques &amp; de la Qualité
        </p>
    </div>
    """
    send_email(to_email, subject, html_body)


def _session_email(to_email: str, subject: str, heading: str, intro: str, rows: list[tuple[str, str]], note: str, button: tuple[str, str] | None = None) -> bool:
    """Gabarit commun aux e-mails de session d'examen. `intro` est du HTML déjà échappé ; `button` = (texte, lien)."""
    lines = "".join(
        f"""<tr>
                    <td style="padding:12px 16px;color:#64748b;font-weight:600;border-bottom:1px solid #e2e8f0;">{escape(label)}</td>
                    <td style="padding:12px 16px;color:#1a237e;font-weight:700;text-align:right;border-bottom:1px solid #e2e8f0;">{escape(value)}</td>
                </tr>"""
        for label, value in rows
    )
    button_html = "" if not button else f"""<div style="text-align:center;margin-top:28px;">
                <a href="{escape(button[1])}"
                   style="display:inline-block;background:#1a237e;color:white;padding:13px 36px;border-radius:10px;text-decoration:none;font-size:14px;font-weight:700;">
                    {escape(button[0])}
                </a>
            </div>"""
    html_body = f"""
    <div style="font-family:'Segoe UI',Arial,sans-serif;max-width:560px;margin:0 auto;background:#f4f6f9;padding:32px 16px;">
        <div style="text-align:center;margin-bottom:28px;">
            <img src="{FRONTEND_URL}/logo.png" alt="IRISQ" width="64" height="64"
                 style="border-radius:50%;border:3px solid #2e7d32;padding:4px;background:white;"/>
            <div style="color:#1a237e;font-weight:800;font-size:12px;letter-spacing:0.25em;text-transform:uppercase;margin-top:8px;">
                IRISQ-CERTIFICATION
            </div>
        </div>
        <div style="background:white;border-radius:16px;padding:32px;border:1px solid #e2e8f0;">
            <h2 style="color:#1a237e;font-size:20px;font-weight:800;text-align:center;margin:0 0 8px;">{escape(heading)}</h2>
            <p style="color:#475569;font-size:14px;line-height:1.7;text-align:center;margin:0 0 24px;">{intro}</p>
            <table style="width:100%;font-size:14px;border-collapse:collapse;background:#f8fafc;border-radius:10px;overflow:hidden;">{lines}</table>
            {button_html}
            <div style="background:#fff8f1;border-left:4px solid #f97316;padding:14px;border-radius:0 8px 8px 0;margin-top:24px;">
                <p style="color:#9a3412;font-size:13px;margin:0;line-height:1.5;">{escape(note)}</p>
            </div>
        </div>
        <p style="text-align:center;color:#94a3b8;font-size:12px;margin-top:20px;">
            © IRISQ — Institut des Risques &amp; de la Qualité
        </p>
    </div>
    """
    return send_email(to_email, subject, html_body)


def notify_surveillant_account(to_email: str, full_name: str) -> bool:
    """Informe une personne qu'elle fait partie des surveillants. Elle n'a rien à faire."""
    return _session_email(
        to_email,
        "Vous faites partie des surveillants — IRISQ Certification",
        "Bienvenue parmi les surveillants",
        f"Bonjour <strong>{escape(full_name)}</strong>,<br>Votre compte surveillant IRISQ Certification est créé.",
        [("Email", to_email), ("Rôle", "Surveillant")],
        "Vous n'avez rien à faire pour le moment, et pas de mot de passe à retenir. "
        "Pour chaque examen à surveiller, vous recevrez un e-mail avec un bouton qui ouvre la session.",
    )


def notify_exam_session(to_email: str, full_name: str, role: str, room: dict, link: str, candidate_count: int | None = None, public_id: str | None = None) -> bool:
    """Convocation à une session d'examen (rôle « Surveillant » ou « Candidat »). La date est en UTC (= heure de Dakar)."""
    is_candidate = role == "Candidat"
    date = room["scheduled_at"]
    rows = [
        ("Votre rôle", role),
        ("Examen", room.get("exam_title") or ""),
        ("Certification", room.get("certification") or ""),
        ("Date", f"{date:%d/%m/%Y}"),
        ("Heure", f"{date:%H:%M} (heure de Dakar, GMT)"),
    ]
    if public_id:
        rows.append(("ID Public", public_id))
    if candidate_count:
        rows.append(("Candidats", str(candidate_count)))
    if is_candidate:
        intro = "Vous êtes convoqué(e) à l'examen ci-dessous."
        note = (
            "Ce lien est personnel, ne le partagez pas. Cliquez dessus quelques minutes avant l'heure, depuis un "
            "ordinateur avec une webcam. La webcam est filmée en direct et l'examen se déroule en plein écran."
        )
    else:
        intro = "Vous êtes désigné(e) pour surveiller l'examen ci-dessous."
        note = (
            "Ce lien est personnel, ne le partagez pas : il donne accès aux webcams des candidats. Le jour de l'examen, "
            "cliquez dessus, vérifiez que les candidats sont là, puis ouvrez la session pour qu'ils puissent commencer."
        )
    return _session_email(
        to_email,
        f"{'Convocation à votre examen' if is_candidate else 'Examen à surveiller'} le {date:%d/%m/%Y à %H:%M} — IRISQ Certification",
        "Convocation à l'examen" if is_candidate else "Un examen à surveiller",
        f"Bonjour <strong>{escape(full_name)}</strong>,<br>{intro}",
        rows,
        note,
        ("Rejoindre ma session d'examen" if is_candidate else "Ouvrir la session de surveillance", link),
    )


def notify_evaluateur_correction_signed(evaluateur_email: str, correcteur_name: str, correcteur_email: str, candidate_count: int):
    """Notifie l'évaluateur qu'un correcteur a terminé et signé toutes ses corrections."""
    subject = f"Corrections terminées — {correcteur_name}"
    html_body = f"""
    <div style="font-family:'Segoe UI',Arial,sans-serif;max-width:560px;margin:0 auto;background:#f4f6f9;padding:32px 16px;">
        <div style="text-align:center;margin-bottom:28px;">
            <div style="color:#1a237e;font-weight:800;font-size:12px;letter-spacing:0.25em;text-transform:uppercase;">
                IRISQ-CERTIFICATION
            </div>
        </div>
        <div style="background:white;border-radius:16px;padding:32px;border:1px solid #e2e8f0;box-shadow:0 2px 8px rgba(0,0,0,.06);">
            <div style="text-align:center;margin-bottom:20px;">
                <div style="display:inline-flex;align-items:center;justify-content:center;width:56px;height:56px;background:#e8f5e9;border-radius:50%;">
                    <span style="font-size:28px;">&#10003;</span>
                </div>
            </div>
            <h2 style="color:#1a237e;font-size:20px;font-weight:800;text-align:center;margin:0 0 8px;">
                Corrections signées
            </h2>
            <p style="color:#475569;font-size:14px;line-height:1.7;text-align:center;margin:0 0 24px;">
                Le correcteur <strong>{correcteur_name}</strong> ({correcteur_email})<br>
                a terminé et signé <strong>{candidate_count} correction(s)</strong>.<br>
                Vous pouvez maintenant procéder à l'évaluation finale.
            </p>
            <div style="text-align:center;margin-top:24px;">
                <a href="{FRONTEND_URL}/evaluateur/corrections"
                   style="display:inline-block;background:#2e7d32;color:white;padding:13px 36px;border-radius:10px;text-decoration:none;font-size:14px;font-weight:700;">
                    Voir les résultats
                </a>
            </div>
        </div>
        <p style="text-align:center;color:#94a3b8;font-size:12px;margin-top:20px;">
            © IRISQ — Institut des Risques &amp; de la Qualité
        </p>
    </div>
    """
    send_email(evaluateur_email, subject, html_body)


def notify_correcteur_relance(to_email: str, full_name: str, pending_count: int, evaluateur_name: str):
    """Envoie une relance au correcteur pour lui rappeler les copies en attente."""
    subject = f"Rappel — {pending_count} copie(s) en attente de correction"
    html_body = f"""
    <div style="font-family:'Segoe UI',Arial,sans-serif;max-width:560px;margin:0 auto;background:#f4f6f9;padding:32px 16px;">
        <div style="text-align:center;margin-bottom:28px;">
            <div style="color:#1a237e;font-weight:800;font-size:12px;letter-spacing:0.25em;text-transform:uppercase;">
                IRISQ-CERTIFICATION
            </div>
        </div>
        <div style="background:white;border-radius:16px;padding:32px;border:1px solid #e2e8f0;box-shadow:0 2px 8px rgba(0,0,0,.06);">
            <div style="text-align:center;margin-bottom:20px;">
                <div style="display:inline-flex;align-items:center;justify-content:center;width:56px;height:56px;background:#fff3e0;border-radius:50%;">
                    <span style="font-size:28px;">&#9201;</span>
                </div>
            </div>
            <h2 style="color:#1a237e;font-size:20px;font-weight:800;text-align:center;margin:0 0 8px;">
                Rappel de correction
            </h2>
            <p style="color:#475569;font-size:14px;line-height:1.7;text-align:center;margin:0 0 24px;">
                Bonjour <strong>{full_name}</strong>,<br>
                <strong>{pending_count} copie(s)</strong> vous ont été assignées et sont toujours en attente de correction.<br>
                L'évaluateur <strong>{evaluateur_name}</strong> attend vos corrections.
            </p>
            <div style="background:#fff8f1;border-left:4px solid #f97316;padding:16px;border-radius:0 8px 8px 0;margin-bottom:24px;">
                <p style="color:#9a3412;font-size:14px;margin:0;line-height:1.5;">
                    Merci de vous connecter et de finaliser vos corrections dès que possible.
                </p>
            </div>
            <div style="text-align:center;">
                <a href="{FRONTEND_URL}/login"
                   style="display:inline-block;background:#1a237e;color:white;padding:13px 36px;border-radius:10px;text-decoration:none;font-size:14px;font-weight:700;">
                    Accéder à mon espace correcteur
                </a>
            </div>
        </div>
        <p style="text-align:center;color:#94a3b8;font-size:12px;margin-top:20px;">
            © IRISQ — Institut des Risques &amp; de la Qualité
        </p>
    </div>
    """
    send_email(to_email, subject, html_body)


def notify_candidate_password_reset(to_email: str, candidate_name: str, public_id: str, new_password: str):
    """Envoie un nouveau mot de passe provisoire après une demande de réinitialisation."""
    subject = f"Réinitialisation de votre mot de passe — {public_id}"
    html_body = f"""
    <div style="font-family: 'Segoe UI', Arial, sans-serif; max-width: 600px; margin: 0 auto; background: #f8fafc; padding: 32px;">
        <div style="background: white; border-radius: 16px; padding: 32px; border: 1px solid #e2e8f0; box-shadow: 0 1px 3px rgba(0,0,0,0.05);">
            <div style="text-align: center; margin-bottom: 24px;">
                <div style="display: inline-block; background: #1a237e; color: white; font-weight: bold; padding: 8px 16px; border-radius: 8px; font-size: 14px; letter-spacing: 0.5px;">
                    IRISQ CERTIFICATION
                </div>
            </div>

            <h2 style="color: #0f172a; font-size: 20px; margin-bottom: 8px; text-align: center;">
                Mot de passe réinitialisé
            </h2>
            <p style="color: #64748b; text-align: center; font-size: 14px; margin-bottom: 24px;">
                Bonjour {candidate_name}, voici votre nouveau mot de passe provisoire pour accéder à votre espace candidat.
            </p>

            <div style="background: #eef2ff; border-left: 4px solid #1a237e; padding: 16px; margin-bottom: 24px; border-radius: 0 8px 8px 0;">
                <table style="width: 100%; font-size: 13px; border-collapse: collapse; background: white; border-radius: 8px; overflow: hidden;">
                    <tr>
                        <td style="padding: 10px 12px; color: #64748b; font-weight: 600; border-bottom: 1px solid #e2e8f0;">Identifiant</td>
                        <td style="padding: 10px 12px; color: #0f172a; font-weight: 700; font-family: monospace; text-align: right; border-bottom: 1px solid #e2e8f0;">{public_id}</td>
                    </tr>
                    <tr>
                        <td style="padding: 10px 12px; color: #64748b; font-weight: 600;">Mot de passe provisoire</td>
                        <td style="padding: 10px 12px; color: #0f172a; font-weight: 700; font-family: monospace; text-align: right;">{new_password}</td>
                    </tr>
                </table>
                <p style="color: #64748b; font-size: 12px; margin: 10px 0 0 0; line-height: 1.5;">
                    Lors de votre prochaine connexion, vous serez invité(e) à définir un nouveau mot de passe personnel.
                </p>
            </div>

            <div style="text-align: center; margin-bottom: 16px;">
                <a href="{FRONTEND_URL}/candidat/login" style="display: inline-block; background: #1a237e; color: white; padding: 12px 28px; border-radius: 10px; text-decoration: none; font-size: 14px; font-weight: 600;">
                    Se connecter à l'espace candidat
                </a>
            </div>

            <div style="background: #fff8f1; border-left: 4px solid #f97316; padding: 14px; margin-top: 16px; border-radius: 0 8px 8px 0;">
                <p style="color: #9a3412; font-size: 13px; margin: 0; line-height: 1.5;">
                    Si vous n'êtes pas à l'origine de cette demande, changez immédiatement votre mot de passe et contactez l'administration.
                </p>
            </div>
        </div>

        <p style="text-align: center; color: #94a3b8; font-size: 12px; margin-top: 24px;">
            Cet email a été envoyé automatiquement par IRISQ Certification.
        </p>
    </div>
    """
    send_email(to_email, subject, html_body)


def notify_candidate_exam_unblocked(to_email: str, candidate_name: str, public_id: str, certification: str):
    """Notifie un candidat que son accès bloqué à l'examen a été rétabli."""
    subject = f"Accès à l'examen restauré — {certification}"
    html_body = f"""
    <div style="font-family: 'Segoe UI', Arial, sans-serif; max-width: 560px; margin: 0 auto; background: #f4f6f9; padding: 32px 16px;">

        <div style="text-align: center; margin-bottom: 28px;">
            <div style="color: #1a237e; font-weight: 800; font-size: 12px; letter-spacing: 0.25em; text-transform: uppercase;">
                IRISQ-CERTIFICATION
            </div>
        </div>

        <div style="background: white; border-radius: 16px; padding: 32px; border: 1px solid #e2e8f0; box-shadow: 0 2px 8px rgba(0,0,0,0.06);">

            <div style="text-align: center; margin-bottom: 20px;">
                <div style="display: inline-flex; align-items: center; justify-content: center; width: 56px; height: 56px; background: #e8f5e9; border-radius: 50%; font-size: 24px;">
                    &#128275;
                </div>
            </div>

            <h2 style="color: #1a237e; font-size: 20px; font-weight: 800; text-align: center; margin: 0 0 12px 0;">
                Accès restauré
            </h2>
            <p style="color: #475569; font-size: 14px; line-height: 1.7; text-align: center; margin: 0 0 24px 0;">
                Bonjour <strong>{candidate_name}</strong>,<br>
                votre accès à l'épreuve technique <strong>{certification}</strong> a été rétabli par l'évaluateur.<br>
                Vous pouvez à nouveau vous connecter à votre espace candidat et passer l'examen.
            </p>

            <div style="background: #f8fafc; border-radius: 12px; padding: 16px; margin-bottom: 24px; border: 1px solid #e2e8f0;">
                <table style="width: 100%; font-size: 13px; border-collapse: collapse;">
                    <tr>
                        <td style="padding: 6px 0; color: #64748b; font-weight: 600;">Identifiant</td>
                        <td style="padding: 6px 0; color: #1a237e; font-weight: 700; font-family: monospace; text-align: right;">{public_id}</td>
                    </tr>
                    <tr>
                        <td style="padding: 6px 0; color: #64748b; font-weight: 600; border-top: 1px solid #e2e8f0;">Certification</td>
                        <td style="padding: 6px 0; color: #0f172a; font-weight: 700; text-align: right; border-top: 1px solid #e2e8f0;">{certification}</td>
                    </tr>
                </table>
            </div>

            <div style="background: #fff1f2; border-left: 4px solid #e11d48; padding: 14px; border-radius: 0 8px 8px 0; margin-bottom: 24px;">
                <p style="color: #9f1239; font-size: 13px; margin: 0; line-height: 1.6;">
                    <strong>Attention :</strong> Un nouveau rechargement de page pendant l'examen entraînera à nouveau le verrouillage de votre accès.
                    Assurez-vous d'avoir une connexion stable avant de commencer.
                </p>
            </div>

            <div style="text-align: center;">
                <a href="{FRONTEND_URL}/candidat/login" style="display: inline-block; background: #1a237e; color: white; padding: 13px 36px; border-radius: 10px; text-decoration: none; font-size: 14px; font-weight: 700;">
                    Accéder à mon espace candidat
                </a>
            </div>
        </div>

        <p style="text-align: center; color: #94a3b8; font-size: 12px; margin-top: 20px;">
            © IRISQ — Institut des Risques &amp; de la Qualité
        </p>
    </div>
    """
    send_email(to_email, subject, html_body)


def notify_exam_started(public_id: str, candidate_name: str, certification: str):
    """Notifie l evaluateur et le jury qu un candidat vient de demarrer son examen."""
    subject = f"Examen demarre - {public_id} - {certification}"
    html_body = f"""
    <div style="font-family:'Segoe UI',Arial,sans-serif;max-width:560px;margin:0 auto;background:#f4f6f9;padding:32px 16px;">
        <div style="text-align:center;margin-bottom:24px;">
            <div style="color:#1a237e;font-weight:800;font-size:12px;letter-spacing:0.25em;text-transform:uppercase;">IRISQ-CERTIFICATION</div>
        </div>
        <div style="background:white;border-radius:16px;padding:32px;border:1px solid #e2e8f0;box-shadow:0 2px 8px rgba(0,0,0,.06);">
            <div style="text-align:center;margin-bottom:20px;">
                <div style="display:inline-flex;align-items:center;justify-content:center;width:56px;height:56px;background:#e8f5e9;border-radius:50%;">
                    <span style="font-size:28px;">&#9654;</span>
                </div>
            </div>
            <h2 style="color:#1a237e;font-size:20px;font-weight:800;text-align:center;margin:0 0 16px;">Examen demarre</h2>
            <p style="color:#475569;font-size:14px;line-height:1.7;text-align:center;margin:0 0 24px;">
                Un candidat vient de demarrer son epreuve technique.
            </p>
            <div style="background:#f8fafc;border-radius:12px;padding:20px;margin-bottom:24px;border:1px solid #e2e8f0;">
                <table style="width:100%;font-size:14px;border-collapse:collapse;">
                    <tr>
                        <td style="padding:8px 0;color:#64748b;font-weight:600;">ID Candidat</td>
                        <td style="padding:8px 0;color:#1a237e;font-weight:700;font-family:monospace;text-align:right;">{public_id}</td>
                    </tr>
                    <tr>
                        <td style="padding:8px 0;color:#64748b;font-weight:600;border-top:1px solid #e2e8f0;">Certification</td>
                        <td style="padding:8px 0;color:#0f172a;font-weight:700;text-align:right;border-top:1px solid #e2e8f0;">{certification}</td>
                    </tr>
                </table>
            </div>
            <div style="text-align:center;">
                <a href="{FRONTEND_URL}/evaluateur/corrections" style="display:inline-block;background:#1a237e;color:white;padding:13px 36px;border-radius:10px;text-decoration:none;font-size:14px;font-weight:700;">
                    Acceder aux corrections
                </a>
            </div>
        </div>
        <p style="text-align:center;color:#94a3b8;font-size:12px;margin-top:20px;">&#169; IRISQ</p>
    </div>
    """
    send_email_multi(EXAM_NOTIFICATION_EMAILS, subject, html_body)


def notify_exam_finished(public_id: str, candidate_name: str, certification: str):
    """Notifie l evaluateur et le jury qu un candidat vient de terminer son examen."""
    subject = f"Examen termine - {public_id} - {certification}"
    html_body = f"""
    <div style="font-family:'Segoe UI',Arial,sans-serif;max-width:560px;margin:0 auto;background:#f4f6f9;padding:32px 16px;">
        <div style="text-align:center;margin-bottom:24px;">
            <div style="color:#1a237e;font-weight:800;font-size:12px;letter-spacing:0.25em;text-transform:uppercase;">IRISQ-CERTIFICATION</div>
        </div>
        <div style="background:white;border-radius:16px;padding:32px;border:1px solid #e2e8f0;box-shadow:0 2px 8px rgba(0,0,0,.06);">
            <div style="text-align:center;margin-bottom:20px;">
                <div style="display:inline-flex;align-items:center;justify-content:center;width:56px;height:56px;background:#e3f2fd;border-radius:50%;">
                    <span style="font-size:28px;">&#10003;</span>
                </div>
            </div>
            <h2 style="color:#1a237e;font-size:20px;font-weight:800;text-align:center;margin:0 0 16px;">Examen termine - Copie soumise</h2>
            <p style="color:#475569;font-size:14px;line-height:1.7;text-align:center;margin:0 0 24px;">
                Un candidat a termine son epreuve et soumis sa copie. Elle est disponible pour correction.
            </p>
            <div style="background:#f8fafc;border-radius:12px;padding:20px;margin-bottom:24px;border:1px solid #e2e8f0;">
                <table style="width:100%;font-size:14px;border-collapse:collapse;">
                    <tr>
                        <td style="padding:8px 0;color:#64748b;font-weight:600;">ID Candidat</td>
                        <td style="padding:8px 0;color:#1a237e;font-weight:700;font-family:monospace;text-align:right;">{public_id}</td>
                    </tr>
                    <tr>
                        <td style="padding:8px 0;color:#64748b;font-weight:600;border-top:1px solid #e2e8f0;">Certification</td>
                        <td style="padding:8px 0;color:#0f172a;font-weight:700;text-align:right;border-top:1px solid #e2e8f0;">{certification}</td>
                    </tr>
                </table>
            </div>
            <div style="text-align:center;">
                <a href="{FRONTEND_URL}/evaluateur/corrections" style="display:inline-block;background:#2e7d32;color:white;padding:13px 36px;border-radius:10px;text-decoration:none;font-size:14px;font-weight:700;">
                    Voir la copie
                </a>
            </div>
        </div>
        <p style="text-align:center;color:#94a3b8;font-size:12px;margin-top:20px;">&#169; IRISQ</p>
    </div>
    """
    send_email_multi(EXAM_NOTIFICATION_EMAILS, subject, html_body)


def notify_candidate_data_deleted(to_email: str, candidate_name: str, public_id: str, certification: str):
    """Informe un candidat que son dossier a ete supprime dans le cadre d une maintenance de la plateforme."""
    subject = f"Maintenance de la plateforme — suppression de votre dossier {public_id}"
    html_body = f"""
    <div style="font-family: 'Segoe UI', Arial, sans-serif; max-width: 600px; margin: 0 auto; background: #f8fafc; padding: 32px;">
        <div style="background: white; border-radius: 16px; padding: 32px; border: 1px solid #e2e8f0; box-shadow: 0 1px 3px rgba(0,0,0,0.05);">
            <div style="text-align: center; margin-bottom: 24px;">
                <div style="display: inline-block; background: #0f172a; color: white; font-weight: bold; padding: 8px 16px; border-radius: 8px; font-size: 14px; letter-spacing: 0.5px;">
                    IRISQ CERTIFICATION
                </div>
            </div>

            <h2 style="color: #0f172a; font-size: 20px; margin-bottom: 8px; text-align: center;">
                Maintenance de la plateforme
            </h2>
            <p style="color: #64748b; text-align: center; font-size: 14px; margin-bottom: 24px;">
                Bonjour {candidate_name}, dans le cadre d'une opération de maintenance de notre plateforme,
                votre dossier de candidature a été supprimé.
            </p>

            <div style="background: #f1f5f9; border-radius: 12px; padding: 20px; margin-bottom: 24px;">
                <table style="width: 100%; font-size: 14px; border-collapse: collapse;">
                    <tr>
                        <td style="padding: 8px 0; color: #64748b; font-weight: 600;">ID Public</td>
                        <td style="padding: 8px 0; color: #0f172a; font-weight: 700; font-family: monospace; text-align: right;">{public_id}</td>
                    </tr>
                    <tr>
                        <td style="padding: 8px 0; color: #64748b; font-weight: 600; border-top: 1px solid #e2e8f0;">Certification</td>
                        <td style="padding: 8px 0; color: #0f172a; text-align: right; border-top: 1px solid #e2e8f0;">{certification}</td>
                    </tr>
                </table>
            </div>

            <p style="color: #475569; font-size: 14px; line-height: 1.6; margin-bottom: 24px;">
                Si vous souhaitez poursuivre votre candidature, vous pouvez soumettre un nouveau dossier
                depuis notre plateforme. Nous nous excusons pour la gêne occasionnée.
            </p>

            <div style="text-align: center;">
                <a href="{FRONTEND_URL}" style="display: inline-block; background: #1a237e; color: white; padding: 13px 36px; border-radius: 10px; text-decoration: none; font-size: 14px; font-weight: 700; letter-spacing: 0.03em;">
                    Accéder à la plateforme
                </a>
            </div>
        </div>

        <p style="text-align: center; color: #94a3b8; font-size: 12px; margin-top: 24px;">
            Cet email a été envoyé automatiquement par IRISQ Certification.
        </p>
    </div>
    """
    send_email(to_email, subject, html_body)
