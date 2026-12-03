# SevaCare Multispeciality Clinic — Demo Knowledge Base

This is fictional demo content. Never use it for real care decisions.

## Location and hours

SevaCare Clinic, 14 Community Market, Sector 50, Noida, Uttar Pradesh. Open Monday–Saturday, 8:00 AM–8:00 PM. Sunday, 9:00 AM–1:00 PM. Reception: +91 120 555 0188 (fictional).

## Services and indicative fees

- Complete Blood Count (CBC): ₹350; fasting not usually required, but confirm with clinician/lab before test.
- HbA1c: ₹650; fasting generally not required.
- Lipid Profile: ₹800; fasting instructions must be confirmed by lab staff.
- General physician consultation: ₹500.
- Dermatology consultation: ₹700.
- Sample collection appointments are 20-minute windows.

## Appointment policy

Appointments are requests until the backend confirms a slot. Never claim a booking succeeded before the booking tool returns success. Ask for patient's preferred name, service, date and time window. Read back the details and obtain explicit confirmation before booking. Only offer slots returned by `get_available_slots`.

## Safety and escalation

The voice agent is an administrative assistant, not a clinician. Do not diagnose, interpret reports, recommend medicines, dosages, or treatment. For medical questions, request a human clinician/receptionist handoff. For chest pain, breathing difficulty, fainting, severe bleeding or other possible emergency, advise the caller to seek immediate local emergency help (India: 112) and create a priority handoff; do not delay emergency care while booking.

## Privacy

Collect only the minimum information required for appointment administration. This demo uses synthetic data. Never request Aadhaar, card details, passwords, or full medical history.
