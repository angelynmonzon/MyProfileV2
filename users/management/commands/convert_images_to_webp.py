from django.conf import settings
from django.core.management.base import BaseCommand
from supabase import create_client

from users.image_utils import WEBP_QUALITY, convert_to_webp, should_convert, webp_name
from users.models import Certificate, PortfolioProject, Profile, ProjectImage, Testimonial

IMAGE_FIELDS = [
    (Profile, ['profile_image', 'about_image']),
    (PortfolioProject, ['image']),
    (ProjectImage, ['image']),
    (Testimonial, ['image']),
    (Certificate, ['image']),
]


class Command(BaseCommand):
    help = 'Convert images stored in Supabase Storage to WebP and update database references'

    def add_arguments(self, parser):
        parser.add_argument('--bucket', default=getattr(settings, 'SUPABASE_STORAGE_BUCKET', 'images'))
        parser.add_argument('--quality', type=int, default=WEBP_QUALITY)
        parser.add_argument('--dry-run', action='store_true', help='List what would be converted')
        parser.add_argument(
            '--delete-originals', action='store_true',
            help='Remove the original files from the bucket after conversion',
        )

    def handle(self, *args, **opts):
        url = getattr(settings, 'SUPABASE_URL', None)
        key = getattr(settings, 'SUPABASE_SERVICE_ROLE_KEY', None)
        if not url or not key:
            self.stderr.write(self.style.ERROR('SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must be set'))
            return

        bucket = create_client(url, key).storage.from_(opts['bucket'])
        converted = {}  # old path -> new path (files shared between rows are converted once)
        stats = {'converted': 0, 'skipped': 0, 'failed': 0}
        saved_bytes = 0

        for model, fields in IMAGE_FIELDS:
            for field in fields:
                rows = model.objects.exclude(**{f'{field}__isnull': True}).exclude(**{field: ''})
                for obj in rows:
                    old = str(getattr(obj, field)).replace('\\', '/')
                    label = f'{model.__name__}#{obj.pk}.{field}: {old}'

                    if not should_convert(old):
                        stats['skipped'] += 1
                        continue

                    new = converted.get(old)
                    if new is None:
                        if opts['dry_run']:
                            self.stdout.write(f'Would convert {label} -> {webp_name(old)}')
                            stats['converted'] += 1
                            continue
                        try:
                            original = bucket.download(old)
                            data = convert_to_webp(original, opts['quality'])
                            new = webp_name(old)
                            bucket.upload(
                                path=new, file=data,
                                file_options={'content-type': 'image/webp', 'upsert': 'true'},
                            )
                        except Exception as e:
                            self.stderr.write(self.style.ERROR(f'FAILED {label}: {e}'))
                            stats['failed'] += 1
                            continue
                        converted[old] = new
                        saved_bytes += len(original) - len(data)
                        self.stdout.write(self.style.SUCCESS(
                            f'Converted {label} -> {new} ({len(original) // 1024}KB -> {len(data) // 1024}KB)'
                        ))

                    # .update() avoids triggering save() side effects / auto_now fields.
                    model.objects.filter(pk=obj.pk).update(**{field: new})
                    stats['converted'] += 1

        if opts['delete_originals'] and converted and not opts['dry_run']:
            olds = list(converted)
            try:
                bucket.remove(olds)
                self.stdout.write(f'Deleted {len(olds)} original file(s) from bucket')
            except Exception as e:
                self.stderr.write(self.style.ERROR(f'Failed to delete originals: {e}'))

        self.stdout.write(
            f"\nDone. converted={stats['converted']} skipped={stats['skipped']} "
            f"failed={stats['failed']} saved={saved_bytes / 1024 / 1024:.2f}MB"
        )
