"""Read a raw .eml file into headers, body text and attachments."""
import email
import hashlib
from dataclasses import dataclass, field
from email import policy
from html.parser import HTMLParser


@dataclass
class EmailAttachment:
    filename: str
    content_type: str
    data: bytes


@dataclass
class EmailMessage:
    subject: str
    sender: str
    received_at: str
    body_text: str
    attachments: list[EmailAttachment] = field(default_factory=list)
    fingerprint: str = ''


class _MailText(HTMLParser):
    """Keep adjacent table cells separate and ignore hidden markup and quoted replies."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.cell: list[str] | None = None
        self.hidden = ''
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        if self.hidden:
            if tag == self.hidden:
                self.depth += 1
            return
        classes = (dict(attrs).get('class') or '').lower().split()
        if tag in ('head', 'script', 'style', 'blockquote') or (tag == 'div' and 'gmail_quote' in classes):
            self.hidden, self.depth = tag, 1
        elif tag in ('td', 'th'):
            self._end_cell()
            self.cell = []
        elif tag in ('br', 'p', 'div', 'tr', 'li'):
            self._break()

    def _break(self):
        if self.cell is None:
            self.parts.append('\n')
        else:
            self.cell.append(' ')

    def _end_cell(self):
        if self.cell is not None:
            self.parts.append(' '.join(''.join(self.cell).split()) or '-')
            self.parts.append('\t')
            self.cell = None

    def handle_endtag(self, tag):
        if self.hidden:
            if tag == self.hidden:
                self.depth -= 1
                if not self.depth:
                    self.hidden = ''
            return
        if tag in ('td', 'th', 'tr'):
            self._end_cell()
        if tag in ('p', 'div', 'tr', 'li'):
            self._break()

    def handle_data(self, data):
        if self.hidden:
            return
        if self.cell is not None:
            self.cell.append(data)
        else:
            self.parts.append(data.replace('\xa0', ' ') if data.strip() else ' ')


def html_to_text(raw_html: str) -> str:
    parser = _MailText()
    parser.feed(raw_html or '')
    parser.close()
    return '\n'.join(line.strip() for line in ''.join(parser.parts).splitlines() if line.strip())


def _decode_text_part(part) -> str:
    try:
        content = part.get_content()
        if isinstance(content, str) and '\ufffd' not in content:
            return content
    except (LookupError, UnicodeDecodeError, ValueError, KeyError):
        pass
    raw = part.get_payload(decode=True)
    if not isinstance(raw, (bytes, bytearray)):
        return str(raw or '')
    charset = (part.get_content_charset() or '').strip()
    candidates = [c for c in (charset, 'utf-8', 'gb18030', 'big5', 'latin-1') if c]
    for enc in candidates:
        try:
            return raw.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode('utf-8', errors='replace')


def read_eml(raw: bytes) -> EmailMessage:
    message = email.message_from_bytes(raw, policy=policy.default)
    subject = _header(message.get('Subject'))
    sender = _header(message.get('From'))
    received_at = _header(message.get('Date'))
    bodies: list[str] = []
    attachments: list[EmailAttachment] = []
    # Outlook and webmail send two renderings of the same body. Prefer the
    # HTML table when present, without concatenating a flattened/plain copy.
    skip = set()
    for part in message.walk():
        if part.get_content_type() == 'multipart/alternative':
            choices = [item for item in part.walk() if not item.get_filename()
                       and item.get_content_type() in ('text/plain', 'text/html')]
            preferred = next((item for item in choices if item.get_content_type() == 'text/plain'
                              and _decode_text_part(item).strip()), None)
            for option in reversed(choices):
                if option.get_content_type() != 'text/html':
                    continue
                body = _decode_text_part(option)
                if (preferred is None or '<table' in body.lower() or '<blockquote' in body.lower()
                        or 'gmail_quote' in body) and html_to_text(body).strip(' \n\t-'):
                    preferred = option
                    break
            if preferred is not None:
                skip.update(item for item in choices if item is not preferred)
        if part in skip:
            continue
        if part.is_multipart():
            if part.get_content_type() == 'message/rfc822':
                nested_subj = _header(part.get('Subject'))
                if nested_subj and nested_subj not in subject:
                    bodies.append(nested_subj)
            continue
        filename = part.get_filename()
        content_type = part.get_content_type()
        payload = part.get_payload(decode=True) or b''
        if filename:
            attachments.append(EmailAttachment(_header(filename), content_type, payload))
            continue
        if content_type == 'text/plain':
            bodies.append(_decode_text_part(part))
        elif content_type == 'text/html':
            bodies.append(html_to_text(_decode_text_part(part)))
    return EmailMessage(
        subject=subject,
        sender=sender,
        received_at=received_at,
        body_text='\n'.join(item for item in bodies if item).strip(),
        attachments=attachments,
        fingerprint=hashlib.sha256(raw).hexdigest(),
    )


def _header(value) -> str:
    if value is None:
        return ''
    return str(value).replace('\r', ' ').replace('\n', ' ').strip()
