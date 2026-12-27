"""
Starting texts for the legal pages. Administrators edit them in the admin panel.

They describe what this software does, but they are drafts, not legal advice.
Lines starting with "## " are headings and "- " are list items. Names in curly
braces are filled in from the settings.
"""

TERMS = """\
These terms are an agreement between you and {business_name} ("we"), {business_address}. By creating an account on {site_name} you accept them.

## The service
You describe an application and artificial intelligence generates its source code for you to download. Your plan decides how many builds you can start each month.

## Your account
- You must be at least 18 years old and able to enter into a contract.
- Give correct information, and keep your password to yourself.
- You are responsible for what happens under your account. Tell us at once if someone else uses it.

## What you may not do
- Ask for software that is illegal, harms people, or attacks, spies on or deceives others.
- Break into, overload or copy the service, or get around its limits.
- Submit content you have no right to use, or other people's personal data without a lawful reason.

We may refuse builds or close accounts that break these rules.

## Your content and the generated code
Your descriptions remain yours. You allow us to process them, including by sending them to the providers that run the AI models, in order to provide the service. As far as the law allows, the code generated for you is yours to use, change and sell. Similar code may be generated for other customers, and AI-generated code may not be protected by copyright.

## Check the code before you rely on it
Generated code can contain mistakes and security problems, even when our automatic checks pass. You are responsible for reviewing and testing it before you use it, especially with personal data, money or anything where a fault could cause harm.

## Paid plans
Paid plans are charged in advance and renew every month until you cancel. You can cancel at any time under Billing; the plan then stays active until the end of the month you paid for. We will tell you in advance about price changes for your subscription. Taxes may be added where the law requires it. Our refund policy is part of these terms.

## Availability and changes
We work to keep the service running, but we do not promise that it is always available or free of errors. We may change or end features, and will give reasonable notice of important changes.

## Liability
To the extent the law allows, the service is provided "as is", we are not liable for indirect losses such as lost profit or data, and our total liability is limited to what you paid us in the 12 months before the claim. Nothing in these terms limits rights that the law does not allow to be limited, including your rights as a consumer.

## Ending this agreement
You can stop using the service and ask us to delete your account at any time. We may end this agreement with reasonable notice, or at once if you seriously break these terms.

## Law and contact
These terms are governed by the law of {governing_law}. Questions: {support_email}.
"""

PRIVACY = """\
This policy explains how {business_name}, {business_address}, handles personal data on {site_name}.

## What we collect
- Account details: your name, email address and password. The password is stored only in a form that cannot be read back.
- What you create: project names, your descriptions and the generated code.
- Payments: your plan, amounts and dates, and the billing name, address and tax number you enter for invoices. Card and bank details go directly to the payment provider; we never receive them.
- Technical data: IP address, browser type and sign-in times, used for security and to prevent abuse.

## Why we use it
- To provide the service, your account and support, which is necessary for our contract with you.
- To keep the service secure and prevent misuse, which is our legitimate interest.
- To meet legal duties, such as keeping accounting records.

We do not sell personal data and do not use it for advertising.

## Who receives it
- Providers that run the AI models receive your project descriptions. Please do not put personal or confidential information in them.
- Payment, email and hosting providers receive what they need to do their work.
- Sign-in providers such as Google or GitHub, if you choose to use one.
- Authorities, when the law requires it.

Some of these providers may process data in other countries. We rely on the safeguards the law requires for this.

## Cookies
We only use cookies that are necessary to keep you signed in. We do not use advertising or tracking cookies.

## How long we keep it
We keep your data while you have an account. After you ask us to delete it, we remove or anonymise it, except records we must keep by law. Backups are overwritten on a regular schedule.

## Your rights
Depending on where you live, you can ask to see, correct, export or delete your data, object to its use, or withdraw consent. Write to {support_email}. You can also complain to your data protection authority.

## Changes
We will post changes to this policy here and tell you about important ones.
"""

REFUNDS = """\
## Trying the service
You can try {site_name} on the starting plan before you pay.

## Cancelling
You can cancel a paid plan at any time under Billing. You are not charged again, and the plan stays active until the end of the month you paid for. We do not usually refund the rest of that month.

## When we refund
We refund a payment if:
- you were charged by mistake or charged twice, or
- a serious fault on our side kept you from using your paid plan and we could not fix it in reasonable time.

Builds that fail do not count towards your monthly limit.

## How to ask
Write to {support_email} within 14 days of the payment, with the email address of your account. We answer within 5 working days. Approved refunds go back to the way you paid, usually within 5 to 10 working days.

Nothing here limits the rights you have under the consumer law of your country.
"""
