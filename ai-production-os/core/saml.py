"""
SAML 2.0 Service Provider implementation.

Generates SP metadata XML, processes SAML assertions from Identity Providers,
and integrates with the organization SSO settings stored in the database.

Environment variables:
    SAML_SP_ENTITY_ID       - SP entity ID (default: http://localhost:8000/saml/metadata)
    SAML_SP_ASSERTION_URL   - ACS URL for receiving assertions
    SAML_SP_CERT            - SP public certificate (PEM)
    SAML_SP_PRIVATE_KEY     - SP private key (PEM)

Uses the python3-saml library (onelogin/python3-saml).
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from xml.etree.ElementTree import Element, SubElement, tostring

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
SAML_SP_ENTITY_ID: str = os.environ.get(
    "SAML_SP_ENTITY_ID", "http://localhost:8000/saml/metadata"
)
SAML_SP_ASSERTION_URL: str = os.environ.get(
    "SAML_SP_ASSERTION_URL", "http://localhost:8000/auth/saml/acs"
)
SAML_SP_CERT: str = os.environ.get("SAML_SP_CERT", "")
SAML_SP_PRIVATE_KEY: str = os.environ.get("SAML_SP_PRIVATE_KEY", "")


class SAMLError(Exception):
    """Raised when a SAML operation fails."""
    pass


# ---------------------------------------------------------------------------
# SP Metadata generation
# ---------------------------------------------------------------------------

def get_saml_metadata(
    org_slug: Optional[str] = None,
) -> str:
    """
    Generate SAML 2.0 SP metadata XML.

    Args:
        org_slug: Optional organization slug for multi-tenant metadata.

    Returns:
        XML metadata string.
    """
    entity_id = SAML_SP_ENTITY_ID
    if org_slug:
        entity_id = f"{entity_id}/{org_slug}"

    now = datetime.now(timezone.utc)
    valid_until = now + timedelta(days=365)

    root = Element( "{urn:oasis:names:tc:SAML:2.0:metadata}EntityDescriptor")
    root.set("entityID", entity_id)
    root.set(
        "{http://www.w3.org/2001/XMLSchema-instance}schemaLocation",
        "urn:oasis:names:tc:SAML:2.0:metadata saml-schema-metadata-2.0.xsd",
    )

    # SPSSODescriptor
    sp_sso = SubElement(root, "{urn:oasis:names:tc:SAML:2.0:metadata}SPSSODescriptor")
    sp_sso.set("protocolSupportEnumeration", "urn:oasis:names:tc:SAML:2.0:protocol")
    sp_sso.set("AuthnRequestsSigned", "false")
    sp_sso.set("WantAssertionsSigned", "true")
    sp_sso.set("validUntil", valid_until.strftime("%Y-%m-%dT%H:%M:%SZ"))

    # NameID formats
    for fmt in [
        "urn:oasis:names:tc:SAML:2.0:nameid-format:transient",
        "urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress",
    ]:
        name_id = SubElement(
            sp_sso, "{urn:oasis:names:tc:SAML:2.0:metadata}NameIDFormat"
        )
        name_id.text = fmt

    # ACS endpoint
    acs = SubElement(sp_sso, "{urn:oasis:names:tc:SAML:2.0:metadata}AssertionConsumerService")
    acs.set("Binding", "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST")
    acs.set("Location", SAML_SP_ASSERTION_URL)
    acs.set("index", "0")
    acs.set("isDefault", "true")

    # SingleLogoutService
    slo = SubElement(sp_sso, "{urn:oasis:names:tc:SAML:2.0:metadata}SingleLogoutService")
    slo.set("Binding", "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect")
    slo.set("Location", f"{SAML_SP_ASSERTION_URL.replace('/acs', '/slo')}")

    # KeyDescriptor (certificate)
    if SAML_SP_CERT:
        key_info = SubElement(sp_sso, "{urn:oasis:names:tc:SAML:2.0:metadata}KeyDescriptor")
        key_info.set("use", "signing")
        key_info_x509 = SubElement(
            key_info, "{http://www.w3.org/2000/09/xmldsig#}KeyInfo"
        )
        x509_data = SubElement(
            key_info_x509, "{http://www.w3.org/2000/09/xmldsig#}X509Data"
        )
        cert_elem = SubElement(
            x509_data, "{http://www.w3.org/2000/09/xmldsig#}X509Certificate"
        )
        # Strip PEM headers/footers and whitespace
        cleaned_cert = (
            SAML_SP_CERT.replace("-----BEGIN CERTIFICATE-----", "")
            .replace("-----END CERTIFICATE-----", "")
            .replace("\n", "")
            .replace(" ", "")
        )
        cert_elem.text = cleaned_cert

    xml_bytes = tostring(root, encoding="unicode")
    return f'<?xml version="1.0" encoding="UTF-8"?>\n{xml_bytes}'


# ---------------------------------------------------------------------------
# SAML assertion processing
# ---------------------------------------------------------------------------

def saml_assertion(
    consumer_url: str,
    assertion_xml: str,
    idp_cert: str,
    expected_entity_id: str,
) -> dict[str, Any]:
    """
    Process a SAML assertion from the IdP.

    Uses the python3-saml library for XML parsing, signature verification,
    and attribute extraction.

    Args:
        consumer_url: The ACS URL where the assertion was posted.
        assertion_xml: Raw SAML assertion XML from the IdP response.
        idp_cert: IdP's signing certificate (PEM or raw base64).
        expected_entity_id: Expected IdP entity ID for validation.

    Returns:
        Dict with keys: ``email``, ``name``, ``attributes`` (raw assertion attributes).

    Raises:
        SAMLError: On validation or parsing failure.
    """
    try:
        from onelogin.saml2.auth import OneLogin_Saml2_Auth
        from onelogin.saml2.response import OneLogin_Saml2_Response
        from onelogin.saml2.settings import OneLogin_Saml2_Settings
    except ImportError:
        raise SAMLError(
            "python3-saml library not installed. Run: pip install python3-saml"
        )

    # Build python3-saml settings
    saml_settings = OneLogin_Saml2_Settings({
        "strict": True,
        "debug": os.environ.get("DEBUG", "false").lower() == "true",
        "sp": {
            "entityId": SAML_SP_ENTITY_ID,
            "assertionConsumerService": {
                "url": consumer_url,
                "binding": "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST",
            },
            "singleLogoutService": {
                "url": consumer_url.replace("/acs", "/slo"),
                "binding": "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect",
            },
            "NameIDFormat": "urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress",
        },
        "idp": {
            "entityId": expected_entity_id,
            "singleSignOnService": {
                "url": "",  # Not needed for ACS-only processing
                "binding": "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST",
            },
            "x509cert": idp_cert,
        },
        "security": {
            "authnRequestsSigned": False,
            "wantAssertionsSigned": True,
            "wantNameId": False,
            "signatureAlgorithm": "http://www.w3.org/2001/04/xmldsig-more#rsa-sha256",
            "digestAlgorithm": "http://www.w3.org/2001/04/xmlenc#sha256",
        },
    })

    # Parse the assertion
    try:
        response = OneLogin_Saml2_Response(saml_settings, assertion_xml)
    except Exception as exc:
        raise SAMLError(f"Failed to parse SAML assertion: {exc}")

    # Verify the assertion
    if not response.is_valid(saml_settings, {}):
        errors = response.get_errors()
        raise SAMLError(f"SAML assertion validation failed: {errors}")

    # Extract attributes
    attrs = response.get_attributes()

    # Flatten single-value attributes
    flat_attrs: dict[str, Any] = {}
    for key, values in attrs.items():
        flat_attrs[key] = values[0] if len(values) == 1 else values

    # Map common attributes
    email = (
        flat_attrs.get("email")
        or flat_attrs.get("http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress")
        or flat_attrs.get("http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress", [None])[0]
        if isinstance(flat_attrs.get("http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress"), list)
        else flat_attrs.get("http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress")
    )

    name = (
        flat_attrs.get("name")
        or flat_attrs.get("displayName")
        or flat_attrs.get("cn")
        or flat_attrs.get("http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name")
    )

    return {
        "email": email,
        "name": name,
        "attributes": flat_attrs,
        "name_id": response.get_nameid(),
    }
