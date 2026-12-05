"""Synthetic workspace data for local evaluation."""

from datetime import date, timedelta
from itertools import cycle

from .ta_data import Account, Record, RecordInput
from .ta_workflow import change, password_hash, save


def seed(db):
    admin = Account(email="maya@demo.example", name="Maya Rao", role="Admin",
                    password=password_hash("TA-Platform-demo-2026!"))
    db.add(admin)
    db.flush()
    today = date.today()

    def add(kind, title, status="Active", parent=None, agency=None, **data):
        return save(db, admin, kind, RecordInput(title=title, status=status,
                    parent_id=parent.id if parent else None, agency_id=agency.id if agency else None, data=data))

    agency = add("agencies", "Bridgewell Search", email="ops@bridgewell.example", commission="12")
    add("agencies", "Northline Partners", email="ops@northline.example", commission="10")
    clients = [add("clients", name, location=city) for name, city in (
        ("Aster Mobility", "Bengaluru"), ("Meridian Systems", "Hyderabad"), ("Northstar Financial", "Pune"))]
    projects = [
        add("projects", "Aster · Digital Engineering", parent=clients[0], manager="Anika Mehta", location="Bengaluru", required_capacity=5, productivity_benchmark=3),
        add("projects", "Meridian · Cloud Centre", parent=clients[1], manager="Dev Kulkarni", location="Hyderabad", required_capacity=3, productivity_benchmark=4),
        add("projects", "Northstar · Data & AI", parent=clients[2], manager="Rhea Sharma", location="Pune", required_capacity=2, productivity_benchmark=3),
    ]
    for name, project, role in zip(
        ["Priya Shah", "Rohan Iyer", "Nisha Menon", "Arjun Rao", "Tara Gupta", "Neha Sethi"],
        cycle(projects), cycle(["Recruiter", "Recruiter", "Coordinator", "Analyst"]),
    ):
        add("resources", name, parent=project, role=role, start=today - timedelta(days=180))
    add("templates", "Aster · Standard offer", parent=clients[0], body="We are pleased to confirm your offer. Your hiring contact will share the joining instructions.")
    roles = [
        "Senior Platform Engineer", "Cloud Security Architect", "Data Engineering Lead", "Product Design Manager",
        "Technical Program Manager", "Principal Software Engineer", "Site Reliability Engineer", "Analytics Engineer",
        "Engineering Manager", "AI Research Engineer", "Product Analyst", "Cloud Operations Lead",
    ]
    requisitions = [
        add("requisitions", role, parent=projects[i % 3], hiring_manager=projects[i % 3].data["manager"],
            business_unit="Technology", team=["Platform", "Cloud", "Data"][i % 3],
            opened=today - timedelta(days=9+i*3), target=today + timedelta(days=14-i*3),
            jd=f"{role}. Design and deliver enterprise systems. Required skills include Python, SQL and stakeholder communication.")
        for i, role in enumerate(roles)
    ]
    first = ["Aarav", "Isha", "Kabir", "Meera", "Ananya", "Aditya", "Sana", "Karan",
             "Riya", "Vikram", "Diya", "Siddharth", "Kavya", "Ishan", "Aditi", "Zoya"]
    last = ["Reddy", "Bose", "Iyer", "Kapoor", "Nair", "Verma", "Das"]
    stages = ["Sourced"] * 19 + ["Screening"] * 16 + ["Interview Rounds"] * 13 + [
        "Final Select"] * 8 + ["Offered"] * 7 + ["Placed"] * 9
    for i, stage in enumerate(stages):
        name = f"{first[i % len(first)]} {last[i // len(first)]}"
        requisition = requisitions[i % len(requisitions)]
        source = agency if i % 7 == 0 else None
        candidate = add("candidates", name, "Sourced", requisition, source,
                        email=f"candidate{i+1}@example.test", source="Agency" if source else "Direct",
                        submitted_on=today - timedelta(days=i % 52 + 2))
        if stage != "Sourced":
            change(db, candidate, admin, stage if stage not in {"Offered", "Placed"} else "Final Select")
        if stage in {"Offered", "Placed"}:
            joined = today - timedelta(days=i % 48 + 1) if stage == "Placed" else today + timedelta(days=12)
            offer = add("offers", name, "Released", candidate, offer_date=joined - timedelta(days=14),
                        joining_date=joined, amount=str(110000+i*2500))
            if stage == "Placed":
                for status in ("Accepted", "Joined"):
                    offer = save(db, admin, "offers", RecordInput(title=name, status=status,
                        parent_id=candidate.id, data=offer.data, version=offer.version), offer)
    db.add(Account(email="agency@demo.example", name="Bridgewell Search", role="Agency", agency_id=agency.id,
                   password=password_hash("TA-Platform-demo-2026!")))
    db.add(Account(email="recruiter@demo.example", name="Priya Shah", role="Recruiter", project_ids=[projects[0].id],
                   password=password_hash("TA-Platform-demo-2026!")))

