"""
Publishes consent version 2026-11-v1 and retires the old boolean flag safely:
users who had research_consent=True are NOT treated as consenting to the new,
versioned text. Their earlier flag is preserved as a 'legacy_unconfirmed'
history event, and the app asks them to read and confirm the current version.
"""

from django.db import migrations
from django.utils import timezone

VERSION = "2026-11-v1"
TITLE = "Učešće u istraživanju NeuroFocus"
BODY = """Ovaj pristanak je dobrovoljan i odvojen od korišćenja aplikacije. NeuroFocus radi isto bez obzira na vašu odluku.

Šta se koristi: rezultati vježbi (uključujući pojedinačne pokušaje i vremena reakcije), fokus sesije (trajanje, prekidi, ocjena) i zabilježena ometanja (vrsta, vrijeme, jačina).

Šta se nikad ne koristi: vaš email, ime, lične bilješke i ciljevi fokus sesija.

Kako: podaci se izvoze za istraživanje tima NeuroFocus pod šifrom učesnika umjesto vašeg naloga. Šifra je ista u svim izvozima, pa se vaši zapisi mogu povezati međusobno, ali ne i sa vašim imenom ili emailom bez pristupa serveru.

Ograničenja: šifrirani podaci nisu potpuno anonimni. Vremena i obrasci korišćenja mogu, uz druge informacije, pomoći da se neko prepozna. Zato se izvozi dijele samo unutar istraživačkog tima.

Povlačenje: pristanak možete povući bilo kada na stranici Nalog. Od tog trenutka vaši podaci ne ulaze ni u jedan novi izvoz. Izvozi napravljeni ranije ne mogu se naknadno izmijeniti.

NeuroFocus nije medicinski alat i rezultati se ne koriste za dijagnozu."""


def forwards(apps, schema_editor):
    Document = apps.get_model("accounts", "ConsentDocument")
    Event = apps.get_model("accounts", "ConsentEvent")
    Profile = apps.get_model("accounts", "Profile")
    Document.objects.update_or_create(version=VERSION, defaults={"title": TITLE, "body": BODY, "is_current": True, "published_at": timezone.now()})
    for p in Profile.objects.filter(research_consent=True):
        Event.objects.create(user_id=p.user_id, document=None, action="legacy_unconfirmed", source="migration", at=p.research_consent_at or timezone.now())
    Profile.objects.filter(research_consent=True).update(research_consent=False, research_consent_version="")


def backwards(apps, schema_editor):
    # Leave the history in place; only unpublish the text.
    apps.get_model("accounts", "ConsentDocument").objects.filter(version=VERSION).update(is_current=False)


class Migration(migrations.Migration):
    dependencies = [("accounts", "0002_versioned_research_consent")]
    operations = [migrations.RunPython(forwards, backwards)]
