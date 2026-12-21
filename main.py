"""Gestion Entreprise - interface mobile (Kivy) au-dessus de backend.py."""
from __future__ import annotations

import os

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput

from backend import GestionEntrepriseDemo

Window.softinput_mode = "below_target"

BLUE = (0.13, 0.35, 0.65, 1)
RED = (0.75, 0.2, 0.2, 1)
GREEN = (0.2, 0.55, 0.3, 1)
GREY = (0.35, 0.35, 0.35, 1)


def btn(text, cb, color=BLUE, h=48):
    b = Button(text=text, size_hint_y=None, height=dp(h), background_normal="",
               background_color=color, color=(1, 1, 1, 1))
    b.bind(on_release=lambda *_: cb())
    return b


def lbl(text, bold=False, size=15, color=(1, 1, 1, 1)):
    l = Label(text=text, markup=True, bold=bold, font_size=dp(size), color=color,
              size_hint_y=None, halign="left", valign="top")
    l.bind(width=lambda w, v: setattr(w, "text_size", (v, None)))
    l.bind(texture_size=lambda w, v: setattr(w, "height", v[1] + dp(8)))
    return l


def field(hint, password=False, text="", multiline=False):
    return TextInput(hint_text=hint, password=password, text=text, multiline=multiline,
                     size_hint_y=None, height=dp(48 if not multiline else 100),
                     write_tab=False, padding=(dp(10), dp(12)))


def scroll_column():
    sv = ScrollView(do_scroll_x=False)
    col = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(8), padding=dp(12))
    col.bind(minimum_height=col.setter("height"))
    sv.add_widget(col)
    return sv, col


class GestionApp(App):
    title = "Gestion Entreprise"

    def build(self):
        Window.clearcolor = (0.08, 0.09, 0.11, 1)
        self.db = GestionEntrepriseDemo(os.path.join(self.user_data_dir, "gestion.db"))
        self.token = None
        self.profile = None
        self.root_box = BoxLayout()
        Clock.schedule_interval(self.check_session, 5)
        self.show_login()
        return self.root_box

    # ---------- utilitaires ----------
    def show(self, widget):
        self.root_box.clear_widgets()
        self.root_box.add_widget(widget)

    def popup(self, title, msg):
        box = BoxLayout(orientation="vertical", padding=dp(10), spacing=dp(10))
        box.add_widget(lbl(msg, size=15))
        p = Popup(title=title, content=box, size_hint=(0.88, None), height=dp(240))
        box.add_widget(btn("OK", p.dismiss))
        p.open()

    def safe(self, fn):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            self.popup("Erreur", str(e))
            return None

    def check_session(self, _dt):
        if not self.token:
            return
        g = self.db.verify_session(self.token)
        if not g["valid"]:
            self.token = None
            self.profile = None
            self.show_login()
            self.popup("Session fermée", g["reason"])

    def logout(self):
        self.token = None
        self.profile = None
        self.show_login()

    def header(self, col, titre, back=None):
        col.add_widget(lbl(f"[b]{titre}[/b]", size=20))
        if back:
            col.add_widget(btn("← Retour", back, GREY, 42))

    # ---------- connexion / inscription ----------
    def show_login(self):
        sv, col = scroll_column()
        col.add_widget(lbl("[b]Gestion Entreprise[/b]", size=24))
        col.add_widget(lbl("Connexion", size=16))
        email = field("E-mail", text="")
        pw = field("Mot de passe", password=True)
        col.add_widget(email)
        col.add_widget(pw)

        def do_login():
            res = self.db.login(email.text, pw.text)
            if not res["ok"]:
                return self.popup("Connexion impossible", res["error"])
            self.token, self.profile = res["token"], res["profile"]
            if self.profile["role"] == "agent":
                self.db.register_token(self.profile["id"], f"app-{self.profile['id']}", "android")
                self.show_agent()
            else:
                self.show_admin()

        col.add_widget(btn("Se connecter", do_login))
        col.add_widget(btn("Créer un compte agent", self.show_signup, GREEN))
        col.add_widget(lbl("Admin par défaut : admin@entreprise.local / admin123 "
                           "(pensez à changer ce mot de passe en production)", size=12,
                           color=(0.7, 0.7, 0.7, 1)))
        self.show(sv)

    def show_signup(self):
        sv, col = scroll_column()
        self.header(col, "Créer un compte agent", self.show_login)
        nom = field("Nom complet")
        email = field("E-mail")
        pw = field("Mot de passe (min 6 caractères)", password=True)
        services = self.db.list_services()
        names = {s["nom"]: s["id"] for s in services}
        default = next((s["nom"] for s in services if s["id"] == "srv-terrain"), services[0]["nom"])
        sp = Spinner(text=default, values=list(names), size_hint_y=None, height=dp(48))
        for w in (nom, email, pw, sp):
            col.add_widget(w)

        def do_signup():
            if not nom.text.strip() or "@" not in email.text or len(pw.text) < 6:
                return self.popup("Champs invalides", "Nom, e-mail valide et mot de passe (6+) requis.")
            try:
                self.db.signup_agent(nom.text, email.text, pw.text, names[sp.text])
            except Exception as e:  # noqa: BLE001
                return self.popup("Erreur", "E-mail déjà utilisé ?\n" + str(e))
            self.show_login()
            self.popup("Compte créé", "En attente d'activation par l'administrateur.")

        col.add_widget(btn("Créer le compte", do_signup, GREEN))
        self.show(sv)

    # ---------- agent ----------
    def show_agent(self):
        sv, col = scroll_column()
        col.add_widget(lbl(f"[b]Agent : {self.profile['nom']}[/b]", size=20))
        col.add_widget(btn("Enregistrer une recette", self.agent_add_recette))
        col.add_widget(btn("Mes recettes", self.agent_recettes))
        col.add_widget(btn("Stocks outils", self.agent_stocks))
        col.add_widget(btn("Mes messages", self.agent_messages))
        col.add_widget(btn("Déconnexion", self.logout, RED))
        self.show(sv)

    def agent_add_recette(self):
        sv, col = scroll_column()
        self.header(col, "Nouvelle recette", self.show_agent)
        lib = field("Libellé")
        amt = field("Montant")
        col.add_widget(lib)
        col.add_widget(amt)

        def save():
            try:
                montant = float(amt.text.replace(",", "."))
                if montant < 0 or not lib.text.strip():
                    raise ValueError("Libellé et montant positif requis.")
            except ValueError as e:
                return self.popup("Erreur", str(e) if "requis" in str(e) else "Montant invalide.")
            rid = self.safe(lambda: self.db.add_recette(self.token, lib.text.strip(), montant))
            if rid:
                self.show_agent()
                self.popup("OK", f"Recette enregistrée ({rid}).")

        col.add_widget(btn("Enregistrer", save, GREEN))
        self.show(sv)

    def agent_recettes(self):
        sv, col = scroll_column()
        self.header(col, "Mes recettes", self.show_agent)
        rows = self.safe(lambda: self.db.list_recettes(self.token)) or []
        if not rows:
            col.add_widget(lbl("Aucune recette."))
        for r in rows:
            col.add_widget(lbl(f"{r['date_recette']}  •  [b]{r['montant']:.2f}[/b]\n{r['libelle']}  ({r['statut']})"))
        self.show(sv)

    def agent_stocks(self):
        sv, col = scroll_column()
        self.header(col, "Stocks outils", self.show_agent)
        for m in self.db.list_stocks():
            low = m["qte"] <= m["seuil"]
            c = (1, 0.6, 0.4, 1) if low else (1, 1, 1, 1)
            col.add_widget(lbl(f"[b]{m['ref']}[/b] {m['nom']}\nStock : {m['qte']} (seuil {m['seuil']})  •  {m['etat']}", color=c))
        self.show(sv)

    def agent_messages(self):
        sv, col = scroll_column()
        self.header(col, "Mes messages", self.show_agent)
        msgs = self.safe(lambda: self.db.list_messages(self.token)) or []
        if not msgs:
            col.add_widget(lbl("Aucun message."))
        for m in msgs:
            col.add_widget(lbl(f"[b]{'' if m['is_read'] else '● '}{m['titre']}[/b]\n{m['corps']}\n[size=12]{m['sender_name']} • {m['created_at'][:16]}[/size]"))
            if not m["is_read"]:
                def mark(mid=m["id"]):
                    self.safe(lambda: self.db.mark_read(self.token, mid))
                    self.agent_messages()
                col.add_widget(btn("Marquer comme lu", mark, GREEN, 40))
        self.show(sv)

    # ---------- admin ----------
    def show_admin(self):
        sv, col = scroll_column()
        col.add_widget(lbl(f"[b]Administration : {self.profile['nom']}[/b]", size=20))
        col.add_widget(btn("Gérer les agents", self.admin_agents))
        col.add_widget(btn("Diffuser un message", self.admin_broadcast))
        col.add_widget(btn("Toutes les recettes", self.admin_recettes))
        col.add_widget(btn("Journal d'activité", self.admin_logs))
        col.add_widget(btn("Déconnexion", self.logout, RED))
        self.show(sv)

    def admin_agents(self):
        sv, col = scroll_column()
        self.header(col, "Agents", self.show_admin)
        users = self.safe(lambda: self.db.list_agents(self.token)) or []
        for u in users:
            statut = "[color=66cc77]actif[/color]" if u["active"] else "[color=ee9955]en attente / suspendu[/color]"
            col.add_widget(lbl(f"[b]{u['nom']}[/b] ({u['role']})\n{u['email']}\n{statut}"))
            if u["role"] == "admin":
                continue

            def toggle(uid=u["id"], act=not u["active"]):
                self.safe(lambda: self.db.set_agent_active(self.token, uid, act))
                self.admin_agents()

            def kick(uid=u["id"]):
                self.safe(lambda: self.db.force_logout(self.token, uid))
                self.popup("OK", "Session révoquée.")

            def delete(uid=u["id"]):
                def go(*_):
                    self.safe(lambda: self.db.delete_agent(self.token, uid))
                    p.dismiss()
                    self.admin_agents()
                box = BoxLayout(orientation="vertical", padding=dp(10), spacing=dp(10))
                box.add_widget(lbl("Supprimer ce compte définitivement ?"))
                p = Popup(title="Confirmation", content=box, size_hint=(0.88, None), height=dp(240))
                box.add_widget(btn("Oui, supprimer", go, RED))
                box.add_widget(btn("Annuler", p.dismiss, GREY))
                p.open()

            row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(6))
            for text, cb, color in (("Suspendre" if u["active"] else "Activer", toggle, GREEN),
                                    ("Déconnecter", kick, BLUE), ("Supprimer", delete, RED)):
                b = Button(text=text, background_normal="", background_color=color, font_size=dp(13))
                b.bind(on_release=lambda *_, f=cb: f())
                row.add_widget(b)
            col.add_widget(row)
        self.show(sv)

    def admin_broadcast(self):
        sv, col = scroll_column()
        self.header(col, "Diffuser un message", self.show_admin)
        titre = field("Titre")
        corps = field("Message", multiline=True)
        col.add_widget(titre)
        col.add_widget(corps)

        def send():
            if not titre.text.strip() or not corps.text.strip():
                return self.popup("Erreur", "Titre et message requis.")
            res = self.safe(lambda: self.db.broadcast(self.token, titre.text.strip(), corps.text.strip(), "ALL"))
            if res:
                self.show_admin()
                self.popup("Diffusé", f"Message envoyé ({res['push_targets']} appareil(s)).")

        col.add_widget(btn("Envoyer à tous", send, GREEN))
        self.show(sv)

    def admin_recettes(self):
        sv, col = scroll_column()
        self.header(col, "Toutes les recettes", self.show_admin)
        rows = self.safe(lambda: self.db.list_recettes(self.token)) or []
        total = sum(r["montant"] for r in rows if r["statut"] == "Encaissée")
        col.add_widget(lbl(f"Total encaissé : [b]{total:.2f}[/b]"))
        for r in rows:
            col.add_widget(lbl(f"{r['date_recette']} • [b]{r['montant']:.2f}[/b]\n{r['libelle']} ({r['statut']})  agent={r['agent_id']}"))
        self.show(sv)

    def admin_logs(self):
        sv, col = scroll_column()
        self.header(col, "Journal d'activité", self.show_admin)
        for l in self.safe(lambda: self.db.list_logs(self.token, 50)) or []:
            col.add_widget(lbl(f"{l['created_at'][:19]}\n[b]{l['actor_name']}[/b] • {l['action']}", size=13))
        self.show(sv)


if __name__ == "__main__":
    GestionApp().run()
