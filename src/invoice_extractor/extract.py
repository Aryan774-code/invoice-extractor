"""Field extraction: turn the text of one invoice into an :class:`Invoice`.

Everything here is regular expressions and layout heuristics. There is no
machine learning and no network access; the trade-off is that unusual layouts
are missed, which the validation step reports as warnings.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from itertools import islice

from invoice_extractor.amounts import (
    GROUP_MARK,
    PAGE_MARK,
    detect_currency,
    detect_style,
    mark_fixed_groups,
    minor_unit,
    plain_spaces,
)
from invoice_extractor.dates import ParsedDate, is_period, parse_date, strip_dates
from invoice_extractor.items import RULE_LINE, find_line_items, lines_above_table
from invoice_extractor.models import Invoice
from invoice_extractor.totals import find_totals
from invoice_extractor.validate import validate_invoice
from invoice_extractor.withholding import read_withholding

#: Longer runs of spaces are shortened to this, and longer lines are cut.
MAX_GAP = 60
MAX_LINE_LENGTH = 1000
#: No line of an invoice has more date labels than this; the rest of them is not looked at.
MAX_LABELS = 20
#: How many characters before the label of a number are searched for words such as "original".
_WORDS_BEFORE = 200

_WIDE_GAP = re.compile(r"\s{2,}|\t")
#: ``12,345``: a comma that groups thousands.
_COMMA_GROUPS = re.compile(r"(?<![\d.,])\d{1,3}(?:,\d{3})+(?![\d,])")
_TOKEN = r"([A-Z0-9][A-Z0-9\-/_.]*)"
_NUMBER_LABELLED = re.compile(
    rf"\b(?:invoice|inv)\.?\s*(?:number|num\.?|no\.?|#|id)[ \t]*[:#]?[ \t]*{_TOKEN}", re.IGNORECASE
)
_NUMBER_LOOSE = re.compile(rf"\binvoice[ \t]*[:#]?[ \t]*{_TOKEN}", re.IGNORECASE)
#: The rest of a number printed in groups, "2026 0042", when nothing else stands in the column.
_MORE_DIGITS = re.compile(r"(?: \d{2,})+(?=\s{2,}|\s*$)")
#: The same after a prefix or around a slash, where one part must be a year: "RE-2027 0042", "2027 / 42", "42 / 2027".
_YEAR_AND_MORE = re.compile(
    r"(?:(?:[A-Z]+[-/]?)?(?:19|20)\d\d(?: \d{2,}|(?: ?/ ?\d+)+)|\d+ ?/ ?(?:19|20)\d\d)(?=\s{2,}|\s*$)", re.IGNORECASE
)
#: "45 Market Road", "12-14 High Street" in the column beside a label: an address, not a number.
_HOUSE = re.compile(r"\d{1,5}(?:[-/]\d{1,3})?[A-Za-z]?,?\s+(?!(?:Dated?|Page)\b)[A-Z][^\W\d_]")
_LABEL_ALONE = re.compile(r"^(?:invoice|inv)\.?\s*(?:number|num\.?|no\.?|#|id)\s*[:#]?$", re.IGNORECASE)
_TITLE_ALONE = re.compile(r"^(?:tax\s+)?invoice\s*[:#]?$", re.IGNORECASE)
#: The same three for a credit note, whose own number counts, not the invoice it refers to.
_CREDIT = r"credit[ \t]+(?:note|memo)"
_CREDIT_NUMBER = rf"(?:{_CREDIT}|credit|memo|cn)"
_CREDIT_LABELLED = re.compile(
    rf"\b{_CREDIT_NUMBER}\.?[ \t]*(?:number|num\.?|no\.?|#|id|ref(?:erence)?\.?)[ \t]*[:#]?[ \t]*{_TOKEN}",
    re.IGNORECASE,
)
_CREDIT_LOOSE = re.compile(rf"\b{_CREDIT}[ \t]*[:#]?[ \t]*{_TOKEN}", re.IGNORECASE)
_CREDIT_LABEL_ALONE = re.compile(
    rf"^{_CREDIT_NUMBER}\.?\s*(?:number|num\.?|no\.?|#|id|ref(?:erence)?\.?)\s*[:#]?$", re.IGNORECASE
)
#: "Number: CN-7", "Document No CN-7" at the start of a column: no word says whose number it is.
_PLAIN_NUMBER = re.compile(
    r"^(?:document\s+|doc\.?\s+|note\s+)?(?:number|num\.?|no\.?)(?:\s*[:#]\s*(.*)|\s+(\S*\d\S*)|)$", re.IGNORECASE
)
_CREDIT_TITLE_ALONE = re.compile(rf"^(?:tax\s+)?{_CREDIT}\s*[:#]?$", re.IGNORECASE)
#: "INVOICE (ORIGINAL FOR RECIPIENT)", "INVOICE - COPY"
_COPY = r"[(/\-\u2013\u2014]\s*(?:original|duplicate|triplicate|copy)\b.*"
_CREDIT_KIND = r"(?:(?:tax|vat|gst|sales|commercial|invoice)\s+)?"
#: A column that is the title "Credit Note", alone or with a number or date,
#: makes the document one. "Credit note CN-9 applied" and "Credit note: on
#: request" on an invoice do not.
_CREDIT_TITLE = re.compile(
    rf"^{_CREDIT_KIND}{_CREDIT}\s*(?:(?:number|num|no|id|date)\b\.?\s*(?:[:#].*|\S*\d.*|[A-Z]+\s\S*\d\S*)?"
    rf"|[:#]\s*(?:\S*\d.*)?|\S*\d\S*|{_COPY})?$",
    re.IGNORECASE,
)
_CREDIT_TITLE_ONLY = re.compile(rf"^{_CREDIT_KIND}{_CREDIT}\s*(?:[:#]|{_COPY})?$", re.IGNORECASE)
#: "INVOICE", "TAX INVOICE - COPY": with such a title first, the document is not a credit note.
_INVOICE_TITLE_ONLY = re.compile(
    rf"^(?:(?:tax|vat|gst|sales|commercial)\s+)?invoice\s*(?:[:#]|{_COPY})?$", re.IGNORECASE
)
_NUMBER_BELOW = re.compile(rf"^#?{_TOKEN}(?=\s|$)", re.IGNORECASE)

_INVOICE_DATE = re.compile(
    r"\b(?:invoice date|issue date|date of (?:issue|invoice)|date issued|issued(?: on)?)\s*[:\-]?\s*",
    re.IGNORECASE,
)
#: The dates a credit note calls its own. Its "Invoice Date" can be that of the invoice it corrects.
_CREDIT_DATE = re.compile(
    rf"\b(?:{_CREDIT}[ \t]+dated?|credit date|issue date|date of issue|date issued|issued(?: on)?)\s*[:\-]?\s*",
    re.IGNORECASE,
)
_CORRECTED = (
    r"(?:original|previous|against|ref(?:erence|ers|erring)?|correct(?:s|ed|ing|ion)?|relat(?:es|ed|ing)"
    r"|regarding|respect)\b"
)
#: What stands before a date of another document: "Original invoice", "Against Invoice No: 7", "Invoice".
_REFERS = re.compile(rf"\b(?:{_CORRECTED}|invoice\b[^()]*\d)[^()]*$|\binvoice\s+$", re.IGNORECASE)
#: The same before the number of an invoice. A digit in between belongs to something else.
_REFERS_TO_NUMBER = re.compile(rf"\b{_CORRECTED}[^()\d]*$", re.IGNORECASE)
#: Before the number on an invoice: "Pro-forma Invoice No: PF-4" counts only if no other number does.
_OTHER_INVOICE = re.compile(
    r"\b(?:pro\s?-?forma|original|previous|replac(?:es|ed|ing)|cancel(?:s|led|ling))\s+(?:tax\s+)?$", re.IGNORECASE
)
_PROFORMA_TITLE = re.compile(r"^\s*pro\s?-?forma(?:\s+invoice)?\s*(?:\s{3}.*|\t.*)?$", re.IGNORECASE)
#: Another document and its number: "Your order 4711", "PO No: 88", "Original invoice INV-1".
#: The number follows at once, so "Mail Order House, 12 High Street" is none.
_OTHER_DOCUMENT = re.compile(
    r"\b(?:orders?|p\.?o|quot(?:e|ation)|estimate|offer|proposal|(?:delivery|dispatch|despatch)\s+note|contract"
    r"|agreement|pro\s?-?forma(?:\s+invoice)?"
    r"|(?:original|previous|against|replac\w+|correct\w+|cancel\w+)\b[^()\d]*\binvoice)\b\.?"
    r"\s*(?:(?:number|num|no|id|ref(?:erence)?)\b\.?)?\s*[:#]*\s*(?=\S*\d)[^()]*$",
    re.IGNORECASE,
)
#: The same words anywhere before a date: it is not the date of this document.
_CORRECTS = re.compile(rf"\b(?:{_CORRECTED}|replac|cancel)", re.IGNORECASE)
#: "Original Invoice Date": the word before the label.
_ORIGINAL = re.compile(r"\b(?:original|previous)\s+(?:invoice\s+)?$", re.IGNORECASE)
#: The number of the document itself. A date further right in that line is its own.
_OWN_NUMBER = re.compile(
    rf"^(?:(?:tax|vat|gst)\s+)?(?:invoice|inv\b|{_CREDIT})\.?\s*(?:(?:number|num|no|id|ref(?:erence)?)\b|[#:]|\S*\d)",
    re.IGNORECASE,
)
#: "Date" on its own, not "Order Date" or "Delivery date". Tried last.
_PLAIN_DATE = re.compile(
    r"(?P<other>\b(?:due|order|ordered|delivery|ship|shipping|shipment|shipped|dispatch|payment|paid|service"
    r"|supply|start|end|expiry|expiration|valid|print|printed|po|purchase|quote|contract|to|until"
    r"|quotation|estimate|offer|proposal|agreement|(?:delivery|dispatch|despatch)\s+note"
    r"|completion|completed|installation|arrival|departure|check-?in|check-?out|event|travel|renewal)\s+)?"
    r"\bdated?\s*[:\-]?\s*",
    re.IGNORECASE,
)
#: What may stand right before a plain "Date" of the document: "Tax Date", "Place and Date".
#: Any other word names a date of something else: "Job Date", "Pickup Date", "Last visit date".
_OWN_DATE = re.compile(
    r"(?:invoice|inv|bill|billing|tax|document|doc|credit|note|memo|statement|receipt|voucher|issue|issuing"
    r"|sales?|transaction|creat(?:ed|ion)|generated|posting|current|today['\u2019]?s|the|our|and|number|no|num|ref|reference|original|copy|page)\.?$",
    re.IGNORECASE,
)
_WORD_BEFORE = re.compile(r"(?:^|[\s(])([^\W\d_](?:[^\W\d_.'\u2019]|-)*\.?)\s+$")
#: What may stand before a date label in its column when the label is an exact one: "Date:", "Tax Invoice Date:",
#: "Invoice No. 7 Date:". These are tried first, so that "Statement Date:" above "Date:" does not count.
_EXACT_DATE = re.compile(
    r"^\s*(?:(?:our|the|this)\s+)?"
    r"(?:(?:(?:tax|vat|gst|sales|credit)\s+)*(?:invoice|inv|bill|billing|document|doc|note|memo)\b\.?"
    r"(?:\s*(?:(?:number|num|no|id)\b|#)?\.?\s*[:#]?\s*\S*\d\S*)?\s*(?:(?:was|is)\s+)?)?$",
    re.IGNORECASE,
)
_EXACT_DUE = re.compile(
    r"^\s*(?:(?:the|this|invoice|payment|total|amount|balance|net|full|is|in)\s+)*$", re.IGNORECASE
)
#: Before "Invoice Date": that of another invoice.
_OTHER_INVOICE_DATE = re.compile(
    r"\b(?:last|next|parent|master|first|second|prior|previous|earlier|original|related)\s+(?:tax\s+)?$", re.IGNORECASE
)
#: Before "Issue Date" or "issued": the papers that have such a date too, "Permit issued", "PO Issue Date".
_OTHER_ISSUED = re.compile(
    r"\b(?:(?:p\.?o|order|quote|quotation|estimate)\.?"
    r"|(?:permit|licen[cs]e|policy|card|cheque|check|passport|certificate|report|ticket|visa|warrant|bond|lc|contract)"
    r"(?:\s+(?:(?:number|num|no|id)\b|#)?\.?\s*[:#]?\s*\S*\d\S*)?)\s+(?:(?:was|is)\s+)?$",
    re.IGNORECASE,
)
#: Before "Date": "E-way Bill Date", "Bill of Lading Date", "Delivery Challan No: 5 Date".
_OTHER_PAPER = re.compile(
    r"\b(?:(?:e-?\s?)?way\s?-?bill|(?:shipping|air)\s+(?:way\s?)?bill|lading|challan|(?:previous|last|prior)\s+statement"
    r"|payment\s+receipt)(?:\s+(?:(?:number|num|no|id)\b|#)?\.?\s*[:#]?\s*\S*\d\S*)?\s+$",
    re.IGNORECASE,
)
#: Before "due": not the payment of this invoice. "Next service due", "Previous balance due", "Deposit due".
_OTHER_DUE = re.compile(
    r"\b(?:returns?|service|deposit|renewal|delivery|instal?lment|discount|inspection|report|filing|maintenance|goods"
    r"|shipment|review|retainer|reminder)\s+(?:(?:is|are|was|will\s+be)\s+)?$|\b(?:previous|prior|last|next|first)\s+(?:[^\W\d_]+\s+){0,2}$|\b(?:early|not)\s+$|(?:\b(?:discount|save)|%\s*off)\b.*$",
    re.IGNORECASE,
)
_DUE_DATE = re.compile(
    r"\b(?:(?:due date|(?:payment )?due(?: date)?)(?: is)?(?: (?:by|before|on or before|on|(?:no|not) later than))?"
    r"|pay(?:able|ment)? (?:by|before|on or before|(?:no|not) later than)|pay(?:able)? on)\s*[:\-]?\s*",
    re.IGNORECASE,
)
#: After the date: "Pay by 10 December 2026 and save 2%". Then it is the last day of the discount.
_FOR_DISCOUNT = re.compile(
    r"^(?:[^.,;\n]|[.,](?=\s?\d))*?\b(?:and|to|for)\b[^.;\n]*?(?:\b(?:discount|sav(?:e|ings?)|rebate)\b|%\s*off\b)", re.IGNORECASE
)
_DATE_DUE = re.compile(r"(?:date due|date)\s*:?\s*", re.IGNORECASE)

#: Payment terms in the place of a due date.
_TERMS = re.compile(r"\b(?:net|days?|weeks?|months?|eom)\b", re.IGNORECASE)
_DATE_LIKE = re.compile(r"\d[./-]\d{1,2}[./-]\d|\d\W*[a-z]{3,}\W+\d{2,4}\b|^[a-z]{3,}\W+\d{1,2}\W+\d{2,4}\b", re.IGNORECASE)

#: What the name of a company ends with.
_LEGAL = r"(?:ltd|limited|llc|llp|inc|plc|gmbh|corp|corporation|company|pty|pvt)\b"
#: What may follow the word for a party inside its label: "Bill To / Ship To", "Buyer (Bill to)".
_ALSO = (
    r"(?:\s*\([^()]*\)|\s*(?:[/&+]|and\b)\s*(?:(?:ship|deliver|bill|sold|invoice)\w*[\s-]+to|customer|client|buyer"
    r"|consignee|(?:delivery|shipping|billing)\s+address)\b)"
)
#: "Customer Name", "Client Details", "Buyer's Name and Address".
_ASPECT = (
    r"(?:\s+(?:(?:company|business)\s+)?(?:name|details|information|info|address)\b"
    r"(?:\s*(?:[/&]|and\b)\s*(?:address|details|contact)\b)?)"
)
#: The group is the text after the label. After "Bill To" a word such as "Address" is the start
#: of a name ("Address Systems Ltd"), unless a colon or nothing follows it. A line that says just
#: "Customer Details Ltd" is a name.
_CUSTOMER = re.compile(
    r"^\s*(?:(?:(?:ship|deliver)\w*[\s-]+to\s*(?:[/&+]|and\b)\s*)?(?:bill(?:ed)?|invoiced?|sold)[\s-]+to\b"
    rf"{_ALSO}*(?:(?:{_ASPECT}|\s+party\b){_ALSO}*(?=\s*(?::|$)))?"
    rf"|(?:customer|client|buyer)\b(?:['\u2019]s(?={_ASPECT}))?(?!\s*(?:no|number|num|id|ref\w*|code|account|vat|gst\w*"
    r"|tax|po|order|phone|tel|e-?mail|contact|services?|copy|care|support)\b|\s*#|['\u2019]"
    rf"|{_ASPECT}\s+{_LEGAL})"
    rf"{_ALSO}*{_ASPECT}?{_ALSO}*)(?:\s*:)?\s*(.*)$",
    re.IGNORECASE,
)
#: "Billing Address:" is the customer's, if no other label names one and it is not that of the vendor.
_BILLING_ADDRESS = re.compile(
    r"^\s*(?:billing|invoic(?:e|ing))(?:\s*(?:[/&]|and\b)\s*(?:shipping|delivery))?\s+address"
    rf"{_ALSO}*\s*(?::|$)\s*(.*)$",
    re.IGNORECASE,
)
#: "14 Harbour Lane" after "Customer Address:". "3M Company" is a name.
_STREET = re.compile(r"\d+(?:[-/]\d+)?[A-Ea-e]?[\s,]")
_STREET_TYPE = (
    r"(?:street|st|road|rd|lane|ln|avenue|ave|boulevard|blvd|drive|dr|highway|hwy|parkway|pkwy|close|crescent|terrace"
    r"|square|sq|way|place|pl|court|ct|row|quay|wharf|gardens|mews)\b\.?"
)
#: A line of an address, never the name of a company: "12 High Street", "Unit 4, Dock Road", "Suite 200",
#: "Whitby YO21 3PU", "Austin, TX 78701". "Park Road Dental", "Unit 4 Studios" and "221B Design" are names.
_ADDRESS = re.compile(
    rf"^(?:\d+(?:[-/]\d+)?[a-z]?,?\s+(?:[^\W\d][\w.'\u2019-]*\s+){{1,4}}{_STREET_TYPE}(?:\s*$|\s*,|\s+(?:unit|suite|ste|apt|floor)\b)"
    r"|(?:unit|suite|ste|flat|apt|apartment|p\.?\s?o\.?\s*box)\.?\s*#?\d+[a-z]?\s*(?:$|,)"
    rf"|(?:unit|suite|ste|flat|apt|apartment)\.?\s*#?\d+[a-z]?\s.*\b{_STREET_TYPE}\s*(?:$|,)"
    r"|(?:\d+(?:st|nd|rd|th)|ground|first|second|third|top)\s+floor\s*(?:$|,)|(?:shop|office|floor|level|building)\s+\d+[a-z]?\s*,"
    r"|.*\b(?-i:[A-Z]{1,2}\d[A-Z\d]?\s\d[A-Z]{2}|[A-Z]{2}\s+\d{5}(?:-\d{4})?|[A-Z]\d[A-Z]\s\d[A-Z]\d)$"
    r"|(?-i:(?:[A-Z]{1,2}-)?\d{5}\s+[A-Z][^\d]*)$)",
    re.IGNORECASE,
)
#: The same without a number. Such a line can be a name ("Abbey Road"), so it is none only below a greeting.
_ROAD = re.compile(
    r"^(?:[^\W\d][\w.'\u2019-]*,?\s+){1,5}(?:street|road|rd|lane|avenue|ave|boulevard|blvd|highway|quay)\b\.?\s*(?:$|,)", re.IGNORECASE
)
_ADDRESS_LABEL = re.compile(r"^[^:]*\baddress\b\s*(?::|$)", re.IGNORECASE)
#: "Customer and supplier agree", "Customer is responsible for ...": a sentence, not a label.
_PROSE = re.compile(r"^(?:and|or|is|are|has|have|will|must|shall|may|agrees?|of|satisfaction)\b")
_VENDOR_WORD = r"(?:from|vendor|seller|supplier|(?:issued|billed) by|(?:bill(?:ed)?|invoiced?) from|service provider)"
_VENDOR = re.compile(
    rf"^\s*{_VENDOR_WORD}(?:['\u2019]s(?={_ASPECT}))?{_ASPECT}?\s*:\s*(.*)$",
    re.IGNORECASE,
)
#: The same words alone in their column. Only used above the item table, in a line of at most two columns.
_VENDOR_ALONE = re.compile(rf"^{_VENDOR_WORD}{_ASPECT}?$", re.IGNORECASE)
#: On a marketplace it is the vendor, in a shop a salesperson ("Sold by: Jane Roe"). Used for a company only.
_SOLD_BY = re.compile(r"^\s*sold by\b\s*:?\s*(.*)$", re.IGNORECASE)
_TO_ALONE = re.compile(r"^to$", re.IGNORECASE)
_CUSTOMER_ALONE = re.compile(rf"^(?:to|(?:customer|client|buyer){_ASPECT}?)$", re.IGNORECASE)
#: A bare "To: Example Corp". Only used when no other customer label is found.
_PLAIN_TO = re.compile(r"^\s*to\s*:\s*(.*)$", re.IGNORECASE)
_PARTY_LABEL = re.compile(
    r"^(?:(?:ship|deliver|bill|sold|invoice)\w*[\s-]+to\b"
    rf"|(?:{_VENDOR_WORD}|to|customer|client|buyer|consignee)"
    rf"(?:{_ASPECT}?{_ALSO}*\s*:|{_ALSO}+\s*$))",
    re.IGNORECASE,
)
#: The label of another header field, with or without its value. "Order Number One Ltd" is a name.
_FIELD = re.compile(
    rf"^(?![^\d:]*\b{_LEGAL}\.?$)"
    r"(?:(?:(?:tax\s+)?invoice|inv|credit\s+(?:note|memo)|(?:purchase\s+)?order|p\.?o|customer|client|account"
    r"|vat|gst|tax|our|your)\.?\s*(?:(?:number|num|no|id|date|ref(?:erence)?)\b|#)"
    r"|(?:number|no|date|date of issue|(?:issue|due|delivery|payment)\s+date|(?:payment\s+)?terms|currency|page"
    r"|ref(?:erence)?|phone|tel|e-?mail|(?:amount|total|balance)\s+due)\.?\s*(?:[:#]|$))",
    re.IGNORECASE,
)
#: The heading of a block or a column, which is not a name: "Invoice Details", "Address".
_HEADING = re.compile(
    r"^(?:(?:(?:invoice|order|payment|delivery|shipping|bank|account|contact|company|project|billing|supplier|seller"
    r"|vendor|customer|client|buyer|consignee|site|service|job)\s+)?(?:details|information|info|summary|address|contact"
    r"|name|location|period|method)"
    r"|(?:remit(?:tance)?|pay(?:able|ment)?|sent|send(?:\s+payment)?|returns?)\s+to|for|consignor|attention|order|credit"
    r"|sales\s?(?:person|rep(?:resentative)?)|account\s+manager|(?:ship(?:ped|ping)?|delivery)\s+via|job(?:\s+site)?|site"
    r"|project|property|description|particulars|reference|(?:payment\s+)?terms|tracking\s+(?:number|no\.?|id)"
    r"|f\.?o\.?b\.?|incoterms?|sold\s+by)$",
    re.IGNORECASE,
)
#: A field that follows a name after a single space, as in the text of some PDFs:
#: "Harbour Ltd Invoice Date: 1 December 2026". The colon is what tells it from a name.
_FIELD_INSIDE = re.compile(
    r"\s+(?:(?:(?:tax\s+)?invoice|inv|credit\s+(?:note|memo)|(?:purchase\s+|your\s+|our\s+)?order|p\.?o|customer|account"
    r"|vat|gst|tax|our|your|due|issue|delivery|payment)\.?\s*(?:number|num|no|id|date|ref(?:erence)?|terms)?\.?\s*#?"
    r"|date|date\s+of\s+issue|terms|currency|page|ref(?:erence)?|phone|tel|e-?mail|(?:amount|total|balance)\s+due"
    r"|(?:ship|deliver|bill|sold)\w*\s+to)\s*:.*$",
    re.IGNORECASE,
)
#: The fields among them whose label is complete. A bare "Date", "Ref" or "Phone" is often only the
#: end of one: "Pickup Date", "Contract Ref", "Mobile Phone".
_FIELD_COMPLETE = re.compile(
    r"\s+(?:(?:tax\s+)?invoice|inv|credit\s+(?:note|memo)|vat|gst|(?:ship|deliver|bill|sold)\w*\s+to"
    r"|(?:due|issue)\s+date)\b",
    re.IGNORECASE,
)
#: Words that labels are made of. What is left of such a word before a field is the
#: beginning of its label and not a name: "Previous | balance due:", "Bank | account:".
_LABEL_WORDS = frozenset(
    "account address amount balance bank billing booking branch business buyer client company consignee contact contract"
    " credit currency customer date delivery department dept details due email fax final gst head holder home hours"
    " id info information invoice issue job main manager member membership mobile name net new no number office order"
    " original our page party payment person phone place po policy previous project property purchase ref reference reg"
    " registered registration rep representative reservation sales seller service shipping site store supplier support"
    " tax tel telephone tenant terms the total trn vat vehicle vendor work works your".split()
)
_ENDS_LEGAL = re.compile(rf"\b{_LEGAL}\.?$", re.IGNORECASE)
#: "$120", "#12", "(30 days)": the value after a label without a colon.
_VALUE = re.compile(r"[^\w\s]*\d")
#: "info@example.com", "www.example.com"
_ONLINE = re.compile(r"\S+@\S|https?:|www\.", re.IGNORECASE)
_ON_RECEIPT = re.compile(r"^(?:due|payable)\s+(?:up)?on\b", re.IGNORECASE)
#: Stamps and copy marks above or beside the title, which are not the name of the vendor.
_STAMP = re.compile(
    r"^[(\[*\s]*(?:(?:un)?paid(?:\s+in\s+full)?|draft|void|(?:past\s+)?(?:over)?due|cancell?ed|final|reminder"
    r"|(?:(?:original|duplicate|triplicate|quadruplicate|extra|office|file|customer|transporter|supplier)(?:'s)?\s+)?copy"
    r"|(?:original|duplicate|triplicate|quadruplicate)"
    r"(?:\s+for\s+(?:the\s+)?(?:recipient|receiver|buyer|customer|consignee|transporter|supplier|seller|office))?)[)\]*\s]*$",
    re.IGNORECASE,
)
#: Greetings and notes that printed forms have above the name: "Thank you for your order!", "Subject to Pune
#: Jurisdiction". The name of a company can begin like that ("Thank You Gifts", "Hello Fresh"), so each has to
#: go on like a sentence or to end.
_GREETING = re.compile(
    r"^\W*(?:(?:many\s+)?(?:thank\s?you|thanks)(?:\s+(?:very|so)\s+much)?"
    r"(?:\W*$|\s+for\s+(?:your|the|being|using|choosing|shopping|visiting|ordering|buying|working|trusting|doing)\b.*)"
    r"|welcome(?:\W*$|\s+to\b.*)|(?:hello|hi|hey|dear)(?:\s+(?:there|all|sirs?|madam|customers?|clients?|friends?)\W*$|\b.*,$|\W*$)"
    r"|good\s+(?:morning|afternoon|evening|day)\W*$|greetings(?:\W*$|\s+from\b.*)|(?:with\s+(?:our\s+)?compliments|best\s+wishes)\W*$"
    r"|(?:season'?s\s+greetings|merry\s+(?:christmas|xmas)|happy\s+(?:new\s+year|holidays|christmas|diwali|easter|eid))[\W\d]*$"
    r"|we\s+(?:(?:appreciate|value)\s+(?:your|you|the)|thank|hope|wish|look\s+forward)\b.*"
    r"|your\s+(?:order|business|custom|payment|support)\s+(?:is|has|was|will)\b.*|here(?:'s|\s+is)\s+your\b.*"
    r"|please\s+(?:find|pay|keep|retain|quote|see|note|read|remit|return|detach|send|make|contact|check|do\s+not)\b.*)$",
    re.IGNORECASE,
)
_NOTE = re.compile(
    r"^\W*(?:(?:all\s+)?(?:disputes?\s+(?:(?:is|are)\s+)?)?subject\s+to\b.*|.*\bjurisdiction(?:\s+only)?\W*$"
    r"|e\.?\s*(?:&|and)\s*o\.?\s*e\.?|no\s+signature\s+(?:is\s+)?(?:required|needed)|this\s+(?:is|invoice|document)\b.*"
    r"|(?:a\s+)?(?:computer|system|electronically)[\s-]generated\b.*"
    r"|(?:since|est(?:d|ablished)?\.?)\s+(?:in\s+)?\d{4})\W*$",
    re.IGNORECASE,
)
#: The heading of Indian and other forms: "|| Shree Ganesh ||", "Om Namah Shivaya", "Praise the Lord".
#: Every word has to be one of these; "Shree Ganesh Traders" is a company.
_DEVOTION = re.compile(
    r"^(?:shr(?:i|ee)(?:ji)?|sri|om|aum|ja[iy]|nama(?:h|ha|ho)?|namo|namaskar|prasann?a?|ganesh(?:a|aya|ay)?|ganpati|krishna|ram(?:a|ji)?"
    r"|radh[ae]y?|sita|swaminarayan|hanuman|bajrang|bali|durga|kali|la(?:x|ksh)mi|maha(?:la(?:x|ksh)mi|dev)|saraswati|sai|baba"
    r"|mata|maa|di|ki|shiv(?:a|aya|ay)?|balaji|venkatesh(?:a|waraya)?|govinda?|hari|hare|vitthal|ambe|bhavani|guru|waheguru"
    r"|satnam|ik|onkar|shubh|subh|labh|bismillah|bismillahir?|ir|ar|rahman(?:ir)?|rahim|raheem|786)$",
    re.IGNORECASE,
)
#: The words that make one of it: "Hari Krishna" alone can be a person.
_INVOCATION = re.compile(
    r"^(?:shr(?:i|ee)(?:ji)?|sri|om|aum|ja[iy]|nama(?:h|ha|ho)?|namo|prasann?a?|waheguru|onkar|bismillah|bismillahir?|786|labh)$",
    re.IGNORECASE,
)
_PRAYER = re.compile(
    r"^\W*(?:in\s+the\s+name\s+of\s+(?:god|allah|the\s+lord)\b.*|praise\s+(?:the\s+lord|god)|god\s+(?:is\s+(?:great|good|love)"
    r"|bless(?:\s+you)?)|in\s+god\s+we\s+trust|.*(?:\u0928\u092e[\u0903:]|\u092a\u094d\u0930\u0938\u0928\u094d\u0928)|\u0965.*\u0965)\W*$",
    re.IGNORECASE,
)
#: Ornaments around such a heading.
_FRAMED = re.compile(r"^(?:\|{1,2}|//|!!|\*+|\u0965|~+|-{2,})\s*(.+?)\s*(?:\|{1,2}|//|!!|\*+|\u0965|~+|-{2,})$")
#: A slogan: "Quality You Can Trust", "Your Trusted Partner", "Customer Satisfaction Is Our Goal".
_SLOGAN = re.compile(
    r"\b(?:you|we)\s+(?:can|need|want|deserve|deliver|are|do|make\s+it)\b|\b(?:you|we)\s+(?:trust|care|love)\W*$"
    r"|\b(?:is|are)\s+(?:our|your)\b|^(?:your|our)\b.*\b(?:partners?|satisfaction|priority|promise|goal|mission|choice|success)\b"
    r"|\bserving\s+you\b",
    re.IGNORECASE,
)
#: A line with more characters is a text, and not looked at further.
_LONGEST_NAME = 150
_SENTENCE_WORD = re.compile(r"\s(?:you|your|we|our|us|that|with|for|from|by|to|is|are|since|where|every)\s")
#: "Some label: value". Up to three words, so that few names with a colon are caught.
_LABEL_AND_VALUE = re.compile(r"^[^\s:]+(?:\s+[^\s:]+){0,2}\s*:(?:\s|$)")
_ATTENTION = re.compile(r"^(?:attn|attention|c/o)\b\.?\s*:?\s*(.*)$", re.IGNORECASE)
_NAME_LABEL = re.compile(r"^(?:(?:company|business|customer|client|buyer)\s+)?name\s*:\s*(.+)$", re.IGNORECASE)
#: A title with anything after it. A dash, slash or bracket may also belong to a company's name.
_TITLE = re.compile(
    r"^\s*(?:(?:(?:tax|vat|gst|sales|commercial|pro\s?-?forma|final|interim|partial|retail|service|export|customer|monthly"
    r"|annual|recurring|deposit|corrected|corrective|revised|original|duplicate|simplified|standard|electronic"
    r"|self[\s-]?billing|cash|credit|bill|memo|sales\s+order|purchase|freelance|consulting|hotel|rental|contractor|progress"
    rf"|your|invoice)(?:\s+|\s*/\s*)){{0,3}}(?:(?:e-?)?invoice|{_CREDIT})"
    r"(?:\s*(?:(?:number|no|num|id)\b|#|\d).*|\s+dated?\b.*\d.*"
    rf"|\s+(?=\S*\d)\S+(?:\s+(?:[(/\-\u2013\u2014]|dated?\b|page\b).*)?|\s*{_COPY}|\s+(?:original|duplicate|copy)"
    r"|(?:\s*[(/]|\s+[\-\u2013\u2014]|\s+for\b)"
    rf"(?!.*\b{_LEGAL}).*"
    r"|\s+(?:summary|statement|details|and\s+receipt))?"
    r"|(?:customer|client|office|file)\s+copy|bill\s+of\s+supply|statement(?:\s+of\s+account)?"
    r"|(?:(?:cash|sales|payment|official)\s+)?(?:bill|receipt)|(?:cash|credit)\s+memo"
    r"|page\s+\d+(?:\s*(?:of|/)\s*\d+)?)\s*$",
    re.IGNORECASE,
)
#: How far below its label a name is looked for.
_BLOCK_LINES = 10
#: Columns of a header: a name or address may hold up to two spaces in a row.
_CELL = re.compile(r"\S+(?: {1,2}\S+)*")


def _value_below(lines: list[str], index: int, column: int) -> str:
    """Return the text under column ``column`` of line ``index``, or ``""``.

    The next non-blank line must have as many columns as this one, or the label
    must be in the first column.
    """
    below = next((line for line in lines[index + 1 :] if line.strip()), "")
    cells, labels = _WIDE_GAP.split(below.strip()), _WIDE_GAP.split(lines[index].strip())
    if len(cells) == len(labels) or column == 0:
        return cells[column].strip()
    return ""


def _filled(lines: list[str]) -> Iterator[tuple[int, str]]:
    """Yield the lines that are not empty, with their index; an empty one has no label."""
    return ((index, line) for index, line in enumerate(lines) if line)


def _number_in(cell: str) -> str | None:
    """Return the invoice number ``cell`` consists of, or starts with if it has letters.

    "14 Harbour Lane" and "2026-12-01" below the word "INVOICE" are not one.
    """
    match = _NUMBER_BELOW.match(cell)
    if match is None or parse_date(cell) is not None:
        return None
    token = match[1].rstrip(".-/_")
    has_letter = any(ch.isalpha() for ch in token)
    is_whole = match.end() == len(cell)
    return token if any(ch.isdigit() for ch in token) and (is_whole or has_letter) else None


def _find_invoice_number(lines: list[str], credit_note: bool = False) -> str | None:
    """Return the document's number.

    On a credit note its own number is tried first, and the number of the
    invoice it corrects ("Original Invoice No: ...") does not count.
    """
    if credit_note:
        number = (
            _search_number(lines, _CREDIT_LABELLED, _CREDIT_LABEL_ALONE)
            or _search_number(lines, _CREDIT_LOOSE, _CREDIT_TITLE_ALONE)
            or _plain_number(lines)
        )
        if number:
            return number
    skip: re.Pattern[str] | None = _REFERS_TO_NUMBER if credit_note else _OTHER_INVOICE
    if not credit_note and any(_PROFORMA_TITLE.match(line) for line in filter(None, lines)):
        skip = None
    number = _search_number(lines, _NUMBER_LABELLED, _LABEL_ALONE, skip) or _search_number(
        lines, _NUMBER_LOOSE, _TITLE_ALONE, skip
    )
    if number or credit_note or skip is None:
        return number
    return _search_number(lines, _NUMBER_LABELLED, _LABEL_ALONE) or _search_number(lines, _NUMBER_LOOSE, _TITLE_ALONE)


def _plain_number(lines: list[str]) -> str | None:
    """Return the number after a label such as "Number:" that starts a column above the item table."""
    for line in filter(None, lines[: lines_above_table(lines)]):
        cells = _WIDE_GAP.split(line.strip())
        for column, cell in enumerate(cells):
            if match := _PLAIN_NUMBER.match(cell):
                value = match[1] or match[2] or (cells[column + 1] if column + 1 < len(cells) else "")
                if number := _number_in(value):
                    return number
    return None


def _search_number(
    lines: list[str], pattern: re.Pattern[str], alone: re.Pattern[str], skip: re.Pattern[str] | None = None
) -> str | None:
    """Return the first number that follows ``pattern``, or stands below a cell that is ``alone``.

    A number with ``skip`` before its label is that of another document and is left out.
    """
    loose = pattern in (_NUMBER_LOOSE, _CREDIT_LOOSE)
    for index, line in _filled(lines):
        for match in pattern.finditer(line):
            if skip and skip.search(_last_column(line[max(0, match.start() - _WORDS_BEFORE) : match.start()])):
                continue
            token = match.group(1).rstrip(".-/_")
            is_date = loose and parse_date(token) is not None
            if any(ch.isdigit() for ch in token) and not is_date:
                if _HOUSE.match(line, match.start(1)) and _WIDE_GAP.search(line[match.start() : match.start(1)]):
                    # The number is below its label, and an address is in the next column.
                    column = len(_WIDE_GAP.split(line[: match.start(1)].strip())) - 1
                    if number := _number_in(_value_below(lines, index, column)):
                        return number
                    continue
                if not loose and (whole := _YEAR_AND_MORE.match(line, match.start(1))):
                    # "PO / Invoice No: 88 / 2027" are two numbers.
                    if "/" not in whole[0] or not line[: match.start()].rstrip().endswith("/"):
                        return whole[0]
                more = None if loose or not token.isdigit() else _MORE_DIGITS.match(line, match.end())
                return token + more[0] if more else token
    for index, line in _filled(lines):
        for column, cell in enumerate(_WIDE_GAP.split(line.strip())):
            if alone.match(cell) and (number := _number_in(_value_below(lines, index, column))):
                return number
    return None


def _of_other_document(line: str, match: re.Match[str], credit_note: bool) -> bool:
    """Whether the date label ``match`` belongs to an order or another document named in ``line``.

    That document stands before the label: in the same column, or in the next one to the left.
    """
    *before, own = _WIDE_GAP.split(line[: match.start()])
    label = match[0].lower()
    if credit_note and _REFERS.search(own):
        return True
    if label.startswith(("invoice", "date")) and _ORIGINAL.search(own):
        return True
    if not label.startswith(("dated", "issued", "date:", "date ", "date-")) and label != "date":
        return False  # "Invoice Date", "Issue date"
    if label.startswith(("date of", "date issued")):
        return False
    before = [cell for cell in before if cell]
    if not label.startswith(("dated", "issued")):
        # "Invoice No: 7   PO No: 88   Date: ..." is a row about this invoice.
        cells = [*before, own]
        if any(_OWN_NUMBER.match(cell) and ("credit" in cell.lower() or not credit_note) for cell in cells):
            return False
    if own.strip():
        return bool(_OTHER_DOCUMENT.search(own))
    # The number can have a column of its own: "PO No:   88   Date:"
    left = " ".join(before[-2:] if len(before) > 1 and not re.search(r"\d", before[-2]) else before[-1:])
    return bool(_OTHER_DOCUMENT.search(left) or (credit_note and re.search(rf"\b{_CORRECTED}.*\d", left, re.IGNORECASE)))


def _names_other_date(before: str) -> bool:
    """Whether the end of ``before`` is the beginning of a label such as "Job Date"."""
    own = _last_column(before)
    word = _WORD_BEFORE.search(own)
    if word is None or _OWN_DATE.match(word[1]):
        return False
    # "Harbour Ltd Date: 1 December 2026" is a name and a label.
    return _name_before(own.strip(), complete=False) is None


def _is_of_something_else(own: str, found: str, label: re.Pattern[str]) -> bool:
    """Whether ``own``, the text before the label ``found`` in its column, makes it the date of something else."""
    if label is _DUE_DATE:
        return _OTHER_DUE.search(own) is not None
    if found.startswith("invoice"):
        return _OTHER_INVOICE_DATE.search(own) is not None
    if label is _PLAIN_DATE:
        # The "Date" of "Last Invoice Date" and of "Permit Issue Date".
        word = re.search(r"\b(invoice|issue)\s+$", own, re.IGNORECASE)
        if word and (_OTHER_INVOICE_DATE if word[1].lower() == "invoice" else _OTHER_ISSUED).search(own[: word.start()]):
            return True
        return _OTHER_PAPER.search(own) is not None
    if "issue" not in found:
        return False
    if _OTHER_ISSUED.search(own):
        return True
    # "Crane issued: 5 October 2026", but not "This invoice was issued on ...".
    return not re.search(r"\b(?:was|is|been)\s+$", own, re.IGNORECASE) and _names_other_date(own)


def _labels(
    line: str, label: re.Pattern[str], credit_note: bool, beside_order: bool = False, exact: bool = False
) -> Iterator[re.Match[str]]:
    """Yield the places of ``label`` in ``line``, without those that name another document's date.

    With ``beside_order`` a plain "Date:" next to the number of an order counts. With ``exact`` only
    a label without other words before it does.
    """
    for match in islice(label.finditer(line), MAX_LABELS):
        if match.groupdict().get("other"):
            continue
        own = _last_column(line[: match.start()])
        if exact and not (_EXACT_DUE if label is _DUE_DATE else _EXACT_DATE).match(own):
            continue
        if _is_of_something_else(own, match[0].lower(), label):
            continue
        if label is _DUE_DATE and _FOR_DISCOUNT.match(line[match.end() :]):
            continue
        if (
            label is _PLAIN_DATE
            and not match[0].lower().startswith("dated")
            and _names_other_date(line[: match.start()])
        ):
            continue
        plain = beside_order and re.match(r"date\b", match[0], re.IGNORECASE)
        if _of_other_document(line, match, credit_note) and not (plain and not _CORRECTS.search(line[: match.start()])):
            continue
        yield match


def _find_date(
    lines: list[str],
    label: re.Pattern[str],
    dayfirst: bool,
    credit_note: bool = False,
    beside_order: bool = False,
    exact: bool = False,
) -> ParsedDate | None:
    for index, line in _filled(lines):
        for match in _labels(line, label, credit_note, beside_order, exact):
            text = line[match.end() :]
            if not text.strip() or line[: match.end()].endswith(("  ", "\t")):
                # Nothing right after the label: look below it, then further right.
                column = len(_WIDE_GAP.split(line[: match.end()].strip())) - 1
                parsed = parse_date(_value_below(lines, index, column), dayfirst=dayfirst)
                if parsed is not None and parse_date(text, dayfirst=dayfirst) is None:
                    return parsed
            parsed = parse_date(text, dayfirst=dayfirst)
            if parsed is not None:
                return parsed
    return None


def _find_unread_date(lines: list[str], label: re.Pattern[str], credit_note: bool) -> str | None:
    """Return the text after a "... date" label that should be a date but cannot be read as one."""
    for index, line in _filled(lines):
        for match in _labels(line, label, credit_note):
            if "date" not in match[0].lower():
                continue  # "Total due: 120.00"
            value = _first_column(line[match.end() :])
            if not value or (":" not in match[0] and match[0].endswith(("  ", "\t"))):
                below = _value_below(lines, index, len(_WIDE_GAP.split(line[: match.end()].strip())) - 1)
                value = below if _DATE_LIKE.search(below) or _TERMS.search(below) else ""
            if any(ch.isdigit() for ch in value) and not re.search(r"\bdate\b", value, re.IGNORECASE):
                return value
    return None


def _first_column(line: str) -> str:
    """Return the text before a wide gap (the left column of a two-column line)."""
    return re.split(r"\s{3,}|\t", line.strip())[0].strip()


def _last_column(line: str) -> str:
    """Return the text after the last wide gap."""
    return re.split(r"\s{3,}|\t", line)[-1]


def _is_heading(text: str) -> bool:
    """Whether ``text`` is the label of a column without its value: "Terms", "Order Date", "Bill To"."""
    return bool(
        _HEADING.match(text)
        or _VENDOR_ALONE.match(text)
        or _CUSTOMER_ALONE.match(text)
        or _PARTY_LABEL.match(text)
        or (_FIELD.match(text) and not any(ch.isdigit() for ch in text))
        or all(map(_is_label_word, text.split()))
    )


def _is_label_word(word: str) -> bool:
    return word.strip(".,:#()/").lower() in _LABEL_WORDS


def _ends_as_label(text: str) -> bool:
    return _is_label_word(text.rsplit(None, 1)[-1]) and not _ENDS_LEGAL.search(text)


def _name_before(text: str, complete: bool) -> str | None:
    """Return the name at the start of ``text``, which stands before the label of a field.

    The last words of ``text`` can belong to that label: "Harbour Ltd Customer | VAT No:".
    When all of them do, as in "Bank | account:" or "Date of | issue:", there is no name.
    Without ``complete`` the label may have words of any kind before it ("Crane | Date:"),
    so a single word is not taken for a name either.
    """
    name = text.strip()
    while name and _is_label_word(name.rsplit(None, 1)[-1]):
        words = name.split()
        if len(words) > 2 and words[0].lower() == "the" and _ENDS_LEGAL.search(name):
            break  # "The Page Company"
        if len(words) > 1 and _ENDS_LEGAL.search(name) and not _is_label_word(words[-2]):
            break  # "Dock Company", not "Our Company"
        name = name[: -len(words[-1])].rstrip()
    words = name.split()
    if not words:
        return None
    if len(words) > 1 and _ENDS_LEGAL.search(name):
        return name
    if words[-1][0].islower() or (len(words) == 1 and not complete):
        return None
    return name


def _without_field(text: str, labelled: bool = False) -> str:
    """Return ``text`` without the header field that follows a name in it.

    ``labelled`` text stands right after a label such as "Bill To:", so it begins with a name.
    """
    match = _FIELD_INSIDE.search(text)
    if match is None:
        return text
    return _name_before(text[: match.start()], labelled or _FIELD_COMPLETE.match(match[0]) is not None) or text


def _is_field(text: str) -> bool:
    """Whether ``text`` is a label with its value, though it is not one that ``_FIELD`` lists.

    That is "Contract Ref: C-12", "Due Date 14 February 2027" or "Payment terms 30 days".
    """
    if _FIELD_INSIDE.search(text) or (re.search(r"\d", text) and strip_dates(text) != text):
        return True
    words = text.split()
    labels = next((index for index, word in enumerate(words) if not _is_label_word(word)), len(words))
    if not labels or _ENDS_LEGAL.search(text):
        return False
    rest = words[labels:]
    # "Project 7 Brewing" is a name, "Project 7" and "Payment terms 30 days" are not.
    return bool(rest) and _VALUE.match(rest[0]) is not None and (labels > 1 or len(rest) == 1)


def _cells(line: str) -> list[tuple[int, str]]:
    """Return the columns of a header line, each with its position."""
    return [(match.start(), match[0]) for match in _CELL.finditer(line)]


def _is_name(text: str) -> bool:
    """Whether ``text`` can be a party's name: not a label, a title, a date or a rule."""
    others = (
        _PARTY_LABEL, _VENDOR_ALONE, _CUSTOMER_ALONE, _FIELD, _HEADING, _ATTENTION, _TITLE, RULE_LINE, _ONLINE, _ON_RECEIPT
    )  # fmt: skip
    return (
        bool(text)
        and text[-1] != ":"
        and not any(other.match(text) for other in others)
        and not is_period(text)
        and not _is_field(text)
    )


def _cell_below(cells: list[tuple[int, str]], column: int, row: list[tuple[int, str]]) -> str:
    """Return the cell of ``row`` that stands under ``cells[column]``, or ``""``."""
    start = cells[column][0]
    position, text = min(row, key=lambda cell: abs(cell[0] - start))
    if abs(position - start) <= 2:
        return text
    if len(row) == len(cells):
        return row[column][1]
    # An indented name under a label on the left.
    return row[0][1] if column == 0 and (len(cells) == 1 or row[0][0] < cells[1][0] - 2) else ""


def _is_address(text: str) -> bool:
    """Whether ``text`` is a line of an address. With a legal form it can also begin with the name."""
    return _ADDRESS.match(text) is not None and re.search(rf"\b{_LEGAL}", text, re.IGNORECASE) is None


def _party_at(lines: list[str], index: int, column: int, value: str) -> str | None:
    """Return the name that belongs to the party label in ``column`` of line ``index``.

    ``value`` is the text after the label in its own column. Without a name
    there, it is in the next column or in the same column of the lines below.
    """
    cells = _cells(lines[index])
    beside = _without_field(cells[column + 1][1]) if column + 1 < len(cells) else ""
    value = _without_field(value, labelled=True)
    if _is_name(value):
        return value
    beside = "" if value or not _is_name(beside) or _LABEL_AND_VALUE.match(beside) else beside
    if beside and not _STREET.match(beside) and not _is_below(lines, index, column, cells, beside):
        return beside
    if is_period(value) or (is_period(beside) and cells[column][1].lower().startswith(("from", "to"))):
        return None  # "From: 1 November 2026   To: 30 November 2026"
    person = None
    started = False
    for line in lines[index + 1 : index + 1 + _BLOCK_LINES]:
        row = _cells(line)
        if not row and started:
            break  # the block ends
        started = started or bool(row)
        text = _without_field(_cell_below(cells, column, row)) if row else ""
        if _PARTY_LABEL.match(text) or _VENDOR_ALONE.match(text) or _TO_ALONE.match(text):
            break
        if match := _NAME_LABEL.match(text):
            return match[1]
        if match := _ATTENTION.match(text):
            person = person or match[1] or None
        elif _is_name(text) and not _LABEL_AND_VALUE.match(text):
            # A street right below the contact person: the person is the customer.
            name = person if person and text[0].isdigit() else text
            # "Bill To   99 Staffing" above a street or the next label: the name was beside it.
            return beside if beside and (_STREET.match(name) or _ends_as_label(name)) else name
    return person or beside or None


def _is_below(lines: list[str], index: int, column: int, cells: list[tuple[int, str]], beside: str) -> bool:
    """Whether the name for a label such as "Bill To" is right below it, and not ``beside`` it.

    Beside it can be the block of the vendor. Below it can be the next label of a
    list: "Bill To   Harbour Ltd" and then "Sales Rep   Jane Roe".
    """
    if not re.search(r"\bto\s*:?$", cells[column][1], re.IGNORECASE):
        # "Customer   Crane Operator": a company right below the label, and none beside it.
        row = _cells(lines[index + 1]) if index + 1 < len(lines) else []
        text = _without_field(_cell_below(cells, column, row)) if row else ""
        company = _ENDS_LEGAL.search(text) and _is_name(text) and not _LABEL_AND_VALUE.match(text)
        return bool(company) and not _ENDS_LEGAL.search(beside)
    rows = [row for line in lines[index + 1 : index + 1 + _BLOCK_LINES] if (row := _cells(line))]
    text, street = [*(_without_field(_cell_below(cells, column, row)) for row in rows[:2]), "", ""][:2]
    if not _is_name(text) or _LABEL_AND_VALUE.match(text) or _STREET.match(text):
        return False
    if _ENDS_LEGAL.search(text):
        return True
    if _ends_as_label(text):
        return False
    return len(text.split()) > 1 or _STREET.match(street) is not None or not _ENDS_LEGAL.search(beside)


def _find_party(lines: list[str], label: re.Pattern[str]) -> str | None:
    """Return the first name with ``label``; labels at the start of a line come first."""
    rows = [(index, _cells(line)) for index, line in _filled(lines)]
    for first in (True, False):
        for index, cells in rows:
            for column, (_, cell) in enumerate(cells):
                match = label.match(cell) if first == (column == 0) else None
                # "Customer" without a colon further right is a column of a table.
                if match is None or not (first or ":" in cell or _PARTY_LABEL.match(cell) or label is _BILLING_ADDRESS):
                    continue
                if _PROSE.match(match[1]):
                    continue
                # "Customer Mobile: 0790 123456", "Client Manager   Jane Roe": a label of its own.
                own = re.match(r"\s*(?:customer|client|buyer)\b", cell, re.IGNORECASE)
                if own and match[1] and not cell[: match.start(1)].rstrip().endswith(":") and _is_other_label(match[1]):
                    continue
                name = _party_at(lines, index, column, match[1].strip())
                if name and _ADDRESS_LABEL.match(cell) and (_STREET.match(name) or _is_address(name)):
                    continue
                # "To: be collected" is a note.
                if name and (label is not _PLAIN_TO or name[0].isupper()):
                    return name
    return None


def _is_other_label(text: str) -> bool:
    """Whether the words after "Customer" go on with its label, up to a colon or the end of the column."""
    if _ENDS_LEGAL.search(text):
        return False  # "Customer Order Number One Ltd"
    if all(_is_label_word(word) for word in text.split()):
        return True
    return _LABEL_AND_VALUE.match(text) is not None and _without_field(text) == text


def _is_code(text: str) -> bool:
    """Whether ``text`` is a number such as "INV-5" or "C-100", or has no letters at all."""
    return not any(ch.isalpha() for ch in text) or (len(text.split()) == 1 and any(ch.isdigit() for ch in text))


def _find_party_alone(lines: list[str], label: re.Pattern[str]) -> str | None:
    """Return the name beside or below a ``label`` without a colon, which fills its column."""
    for index, line in _filled(lines[: lines_above_table(lines)]):
        cells = _cells(line)
        if len(cells) > 2:
            continue  # the header of a table: "From   To   Nights"
        for column, (_, cell) in enumerate(cells):
            name = _party_at(lines, index, column, "") if label.match(cell) else None
            if name and not name[0].islower() and not _is_code(name):
                return name
    return None


def _is_note(text: str) -> bool:
    """Whether ``text`` is a greeting, a legal note or a religious heading above the name of the vendor."""
    addressed = re.match(r"\W*(?:welcome\s+to|(?:thank\s?you|thanks)\s+for\s+(?:choosing|using|shopping))\b", text, re.IGNORECASE)
    if _ENDS_LEGAL.search(text):
        return addressed is not None  # "Thank You Gifts Ltd", but not "Welcome to Acme Ltd"
    if len(text) > _LONGEST_NAME:
        return False
    if _GREETING.match(text) or _NOTE.match(text) or _PRAYER.match(text):
        return True
    framed = _FRAMED.match(text)
    words = (framed[1] if framed else text).split()
    strong = framed or any(re.match(r"(?:nam[ao]|prasan|bismillah|waheguru|onkar|786)", word, re.IGNORECASE) for word in words)
    return bool(strong) and _is_devotion(words)


def _is_devotion(words: list[str]) -> bool:
    return all(_DEVOTION.match(word) for word in words) and any(_INVOCATION.match(word) for word in words)


def _is_slogan(text: str) -> bool:
    """Whether ``text`` is a slogan or a sentence. It may be a name all the same, so it is not skipped."""
    words = text.split()
    if len(text) > _LONGEST_NAME:
        return True
    if _ENDS_LEGAL.search(text):
        return False
    if len(words) > 1 and _is_devotion(words):
        return True  # "Jai Shree Ram" is an invocation or a shop
    if _SLOGAN.search(text) or (len(words) > 2 and text[-1] in "!?"):
        return True
    # "Built to last.", "Printing with passion for you". "Made by Hand" and "Vistula Sp. z o.o." are names.
    if len(words) < 3 or not words[-1][0].islower():
        return False
    ends = re.search(r"\s(?!bros|cie)[a-z]{3,}\.$", text)
    return ends is not None or ("." not in text and _SENTENCE_WORD.search(text) is not None)


def _beside_title(cells: list[tuple[int, str]]) -> str | None:
    """Return the name of the vendor in the columns to the right of the title, ``cells[0]``."""
    for _, cell in cells[1:]:
        text = _without_field(cell)
        if not _is_name(text) or ":" in text or _STREET.match(text) or _STAMP.match(text) or _is_code(text):
            continue
        if _is_address(text):
            continue
        if _is_note(text) or _is_slogan(text):
            continue
        # "Thank you for your business" is no name.
        if _ENDS_LEGAL.search(text) or not text.rsplit(None, 1)[-1][0].islower():
            return text
    return None


def _find_vendor(lines: list[str], number: str | None = None) -> str | None:
    """Return the vendor: the name with such a label, or the first name of the header.

    ``number`` is the number of the document. It can stand alone below its label.
    """
    name = _find_party(lines, _VENDOR)
    if name is None or _is_address(name):
        name = _first_name(lines, number) or _find_party_alone(lines, _VENDOR_ALONE)
    if name and not _is_address(name):
        return name
    name = _find_party(lines[: lines_above_table(lines)], _SOLD_BY)
    return name if name and _ENDS_LEGAL.search(name) else None


def _first_name(lines: list[str], number: str | None) -> str | None:
    noted = False  #: a greeting or a note stood above the name
    address = None  #: where an address beside the title begins; the lines below it go on with it
    for index, line in _filled(lines):
        cells = _cells(line)
        if address is not None and cells and cells[0][0] >= address - 2:
            continue
        candidate = _without_field(_first_column(line))
        if not candidate or candidate == number or RULE_LINE.match(candidate) or _is_own_date(candidate):
            continue
        if _STAMP.match(candidate):
            continue
        if _is_note(candidate):
            noted = True
            if (name := _beside_title(cells)) and _ENDS_LEGAL.search(name):
                return name
            continue
        if _TITLE.match(candidate):
            if not any(ch.isdigit() for ch in candidate) and not _FIELD.match(candidate):
                if name := _beside_title(cells):
                    return name
            elif (name := _beside_title(cells)) and (start := _address_below(lines, index, cells, name)) is not None:
                # "INVOICE No. 10      Brook Farm Shop" above "12 High Street"
                if name != _find_customer(lines):
                    return name
                address = start if address is None else address
            if address is None:
                address = next((start for start, cell in cells[1:] if _STREET.match(cell) or _is_address(cell)), None)
            continue
        label = _CUSTOMER.match(candidate)
        if ":" in candidate or not any(ch.isalpha() for ch in candidate) or not _is_name(candidate):
            return None
        if _is_address(candidate) or _is_slogan(candidate) or (noted and not _can_follow_note(candidate, lines)):
            return None
        return None if label and not label[1] else candidate
    return None


def _address_below(lines: list[str], index: int, cells: list[tuple[int, str]], name: str) -> int | None:
    """Return the position of ``name``, a cell of line ``index``, if an address stands in the two lines below it."""
    start = next(start for start, cell in cells if _without_field(cell) == name)
    below = [_cells(line) for line in lines[index + 1 : index + 5] if line][:2]
    texts = [cell for row in below for position, cell in row if abs(position - start) <= 2]
    return start if any(_STREET.match(text) or _is_address(text) for text in texts) else None


def _can_follow_note(text: str, lines: list[str]) -> bool:
    """Whether ``text`` below a greeting can be the vendor: no address, rest of the sentence or the customer."""
    if _STREET.match(text) or _ROAD.match(text) or _is_address(text):
        return False
    return not text[0].islower() and text != _find_customer(lines)


def _is_own_date(text: str) -> bool:
    """Whether ``text`` is a date of the document with its label: "Date of issue January 15, 2027"."""
    for label in (_INVOICE_DATE, _DUE_DATE, _DATE_DUE):
        if (match := label.match(text)) and parse_date(text[match.end() :]) is not None:
            return True
    return False


def _find_customer(lines: list[str], vendor: str | None = None) -> str | None:
    """Return the customer. A "Billing Address" counts last, and only if ``vendor`` does not stand in it."""
    name = _find_party(lines, _CUSTOMER) or _find_party(lines, _PLAIN_TO) or _find_party_alone(lines, _CUSTOMER_ALONE)
    if name:
        return name
    header = lines[: lines_above_table(lines)]
    name = _find_party(header, _BILLING_ADDRESS)
    if name is None or name[0].islower() or _is_code(name) or (vendor and _in_billing_address(header, vendor)):
        return None
    return name


def _in_billing_address(header: list[str], vendor: str) -> bool:
    """Whether ``vendor`` stands in the block of a "Billing Address": then it is where the vendor gets its post."""
    for index, line in _filled(header):
        cells = _cells(line)
        for column, (_, cell) in enumerate(cells):
            if _BILLING_ADDRESS.match(cell):
                rows = [row for below in header[index + 1 : index + 1 + _BLOCK_LINES] if (row := _cells(below))]
                block = [cell, *(_cell_below(cells, column, row) for row in rows[:3])]
                return any(vendor.lower() in text.lower() for text in block)
    return False


def _is_credit_note(lines: list[str]) -> bool | None:
    """Whether the title of the document is "Credit Note", or ``None`` if its header leaves that open.

    An invoice can name one in an item, in its totals or in a remark ("Credit note CN-9").
    So the title with a number counts only above the items, and neither counts below the title
    of an invoice. Alone in its line it counts below the items too, if nothing has the number
    of an invoice before it.
    """
    above = lines_above_table(lines)
    numbered = False
    open_ = False
    for index, line in _filled(lines):
        cells = [cell for _, cell in _cells(line)]
        first = _first_column(line)
        if _CREDIT_TITLE_ONLY.match(first):
            return index < above or not numbered
        if _CREDIT_TITLE.match(first) and index < above:
            return True
        if any(_INVOICE_TITLE_ONLY.match(cell) for cell in cells):
            return False
        numbered = numbered or any(_NUMBER_LABELLED.match(cell) or _LABEL_ALONE.match(cell) for cell in cells)
        if index < above:
            title = _credit_title_on_the_right(lines[:above], index)
            if title:
                return True
            open_ = open_ or title is None
    return None if open_ else False


def _credit_title_on_the_right(header: list[str], index: int) -> bool | None:
    """Whether a column after the first one of line ``index`` is the title "Credit Note".

    There "Credit Note No: CN-9" can also be a reference on an invoice. It is one below the title of
    an invoice. After the number of an invoice it can be either, which is ``None``.
    """
    cells = _WIDE_GAP.split(header[index].strip())
    found = next((cell for cell in cells[1:] if _CREDIT_TITLE.match(cell)), None)
    if found is None:
        return False
    if _CREDIT_TITLE_ONLY.match(found) and not found.endswith(":"):
        # "Order   Credit Note   Terms" is a row of labels.
        return not any(_is_heading(cell) for cell in cells if cell != found)
    if not any(ch.isdigit() for ch in found):
        return False
    titled = any(_INVOICE_TITLE_ONLY.match(cell) for line in header for _, cell in _cells(line))
    before = (cell for line in header[: index + 1] for cell in _WIDE_GAP.split(line.strip()))
    if titled:
        return False
    return None if any(_OWN_NUMBER.match(cell) and "credit" not in cell.lower() for cell in before) else True


def extract_invoice(
    text: str,
    source: str = "",
    *,
    dayfirst: bool = False,
    today: date | None = None,
) -> Invoice:
    """Extract an :class:`Invoice` from plain text and validate it.

    ``dayfirst`` settles ambiguous numeric dates such as ``03/04/2026``.
    ``today`` is only used for the "date in the future" check and defaults to
    the current date.
    """
    text = text.removeprefix("\ufeff").replace(GROUP_MARK, " ").replace(PAGE_MARK, " ")
    # A form feed is a page break: the item table may go on below it.
    text = text.replace("\f", f"\n{PAGE_MARK}\n")
    text = re.sub(r"\r\n?|[\v\u2028\u2029]", "\n", text)
    # Very wide gaps and very long lines carry no extra meaning and make the
    # patterns slow, so both are cut down before anything is matched.
    text = re.sub(rf"[ \t]{{{MAX_GAP},}}", " " * MAX_GAP, text)
    cut = [line[:MAX_LINE_LENGTH] for line in text.split("\n")]
    too_long = len(text) - sum(map(len, cut)) - (len(cut) - 1)
    text = "\n".join(cut)
    # A typographic minus is a sign wherever it touches a number or a currency.
    text = re.sub(r"\u2212|(?<=\s)\u2013(?=[\d$\u20ac\u00a3\u20b9])", "-", text)
    marked = mark_fixed_groups(text)
    style = detect_style(marked)
    text = plain_spaces(text).replace(PAGE_MARK, "")
    lines = [line.rstrip() for line in text.split("\n")]
    invoice = Invoice(source=source)
    if too_long:
        invoice.warnings.append(
            f"lines longer than {MAX_LINE_LENGTH} characters were cut; {too_long} character(s) were not read"
        )

    is_credit_note = _is_credit_note(lines)
    if is_credit_note is None:
        invoice.warnings.append(
            "document type is uncertain: the header names both an invoice and a credit note; read as an invoice"
        )
    credit_note = bool(is_credit_note)
    if credit_note:
        invoice.document_type = "credit_note"
    invoice.invoice_number = _find_invoice_number(lines, credit_note)
    invoice.vendor = _find_vendor(lines, invoice.invoice_number)
    invoice.customer = _find_customer(lines, invoice.vendor)
    invoice.currency = detect_currency(re.sub(r" {3,}", "  ", text))

    invoice_date = (_CREDIT_DATE, _PLAIN_DATE, _INVOICE_DATE) if credit_note else (_INVOICE_DATE, _PLAIN_DATE)
    header = lines[: lines_above_table(lines)]
    for field_name, labels in (("invoice_date", invoice_date), ("due_date", (_DUE_DATE,))):
        parsed, unread = None, None
        for label in labels:
            # An exact label counts before one with other words. A "Date" below the header can be a column.
            parsed = (
                _find_date(header, label, dayfirst, credit_note, exact=True)
                or (_find_date(lines, label, dayfirst, credit_note, exact=True) if label is _DUE_DATE else None)
                or _find_date(lines, label, dayfirst, credit_note)
            )
            if parsed is not None:
                break
            unread = unread or _find_unread_date(lines, label, credit_note)
        if parsed is None and not unread and field_name == "invoice_date" and not credit_note:
            # "PO No: 88      Date: ..." is often a row about this invoice. It counts when no other date does.
            parsed = _find_date(lines, _PLAIN_DATE, dayfirst, beside_order=True)
        if unread and _TERMS.search(unread) and not _DATE_LIKE.search(unread):
            invoice.warnings.append(f'{field_name} is not a date but payment terms: "{unread[:60]}"')
        elif unread:
            invoice.warnings.append(f'{field_name} could not be read: "{unread[:60]}" is not a date in a known format')
        if parsed is None:
            continue
        setattr(invoice, field_name, parsed.value)
        if parsed.ambiguous:
            order = "day/month" if dayfirst else "month/day"
            invoice.warnings.append(
                f"{field_name} is ambiguous; read as {parsed.value.isoformat()} ({order} order)"
            )

    # Yen, won and dong have no decimals, so "1.250" is 1250 unless the commas do the grouping.
    if minor_unit(invoice.currency) == 1 and not style.decimal_comma and not _COMMA_GROUPS.search(marked):
        style = replace(style, decimal_comma=True)

    table_lines = [line.rstrip() for line in marked.split("\n")]
    invoice.line_items, item_lines = find_line_items(table_lines, style, invoice.warnings)
    rest = [line for index, line in enumerate(table_lines) if index not in item_lines and line != PAGE_MARK]
    rest = read_withholding(table_lines, rest, invoice, style)
    find_totals(rest, invoice, style)
    invoice.warnings.extend(validate_invoice(invoice, today=today))
    return invoice
