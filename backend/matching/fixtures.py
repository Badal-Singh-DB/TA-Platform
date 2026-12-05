"""Generate the fictional library from a stable seed and an authored core."""

import json
from pathlib import Path
from random import Random

DATA = Path(__file__).with_name("data")
LOCATIONS = ("Pune", "Bengaluru", "Hyderabad", "Mumbai", "Delhi", "Chennai")
FAMILIES = (
    ("Data Engineer", ("Python", "SQL", "Airflow", "Spark", "Snowflake", "dbt", "Kafka")),
    ("Platform Engineer", ("Kubernetes", "Terraform", "AWS", "Docker", "Linux", "Prometheus", "Helm")),
    ("Frontend Engineer", ("React", "TypeScript", "CSS", "Accessibility", "Vite", "Testing Library", "HTML")),
    ("ML Engineer", ("Python", "PyTorch", "Information Retrieval", "Pandas", "FastAPI", "FAISS", "Docker")),
    ("Security Engineer", ("Threat Modeling", "SIEM", "IAM", "Incident Response", "Python", "Linux", "Cloud Security")),
    ("Product Designer", ("Figma", "User Research", "Accessibility", "Prototyping", "Interaction Design", "Design Systems")),
    ("Analytics Engineer", ("SQL", "dbt", "Snowflake", "Tableau", "Python", "Power BI", "Data Modeling")),
    ("Backend Engineer", ("Python", "FastAPI", "PostgreSQL", "Redis", "Docker", "SQL", "Celery")),
    ("Mobile Engineer", ("Kotlin", "Swift", "Compose", "SwiftUI", "React Native", "TypeScript")),
    ("QA Engineer", ("Playwright", "Python", "Testing Library", "Selenium", "API Testing", "SQL")),
)
CORE = (
    ("Data Engineer", "Pune", 5, "Python|SQL|Airflow|Spark|Snowflake"),
    ("Analytics Engineer", "Mumbai", 4, "SQL|dbt|Snowflake|Tableau|Data Modeling"),
    ("Data Pipeline Engineer", "Bengaluru", 4, "Python|Structured Query Language|Workflow Orchestration|Apache Spark|Kafka"),
    ("Platform Engineer", "Pune", 6, "Kubernetes|Terraform|AWS|Docker|Linux"),
    ("Infrastructure Engineer", "Chennai", 4, "K8s|Infrastructure as Code|Amazon Web Services|Helm|Linux"),
    ("Site Reliability Engineer", "Hyderabad", 7, "Kubernetes|Prometheus|Linux|Docker|Grafana"),
    ("Frontend Engineer", "Delhi", 5, "React|TypeScript|CSS|Accessibility|Vite"),
    ("UI Engineer", "Pune", 4, "ReactJS|TS|Web Accessibility|HTML|Testing Library"),
    ("Product Designer", "Bengaluru", 5, "Figma|User Research|Accessibility|Prototyping|Design Systems"),
    ("ML Engineer", "Hyderabad", 5, "Python|PyTorch|Information Retrieval|Pandas|FastAPI|FAISS"),
    ("Search Engineer", "Pune", 4, "Python|Torch|Semantic Search|FAISS|Vector Search"),
    ("Data Scientist", "Mumbai", 6, "Python|Pandas|PyTorch|SQL|Experiment Design"),
    ("Security Engineer", "Chennai", 6, "Threat Modeling|SIEM|IAM|Incident Response|Linux"),
    ("Incident Response Analyst", "Pune", 5, "Security Operations|Threat Modelling|Identity Access Management|Incident Response|Cloud Security"),
    ("Cloud Engineer", "Bengaluru", 4, "AWS|Terraform|IAM|Cloud Security|Docker"),
    ("Frontend Intern", "Pune", 1, "React|TypeScript|CSS|HTML"),
    ("Junior Data Engineer", "Chennai", 1, "Python|SQL|Airflow|Spark"),
    ("Research Engineer", "Delhi", 3, "Rust|C++|Information Retrieval|FAISS"),
    ("Backend Engineer", "Mumbai", 6, "Python|FastAPI|PostgreSQL|Redis|Docker"),
    ("Mobile Engineer", "Hyderabad", 5, "Kotlin|Swift|React Native|TypeScript|Compose"),
    ("Cloud Security Architect", "Mumbai", 9, "IAM|Cloud Security|AWS|Threat Modeling|Incident Response"),
    ("SRE Team Lead", "Bengaluru", 11, "Kubernetes|Terraform|Platform Operations|AWS|Linux"),
    ("Search Researcher", "Chennai", 3, "PyTorch|FAISS|Python|Information Retrieval"),
    ("Front-end Accessibility Engineer", "Mumbai", 6, "React|Accessibility|TypeScript|CSS|Design Systems"),
    ("Reporting Analyst", "Delhi", 2, "Tableau|Power BI|SQL|Excel"),
    ("Junior QA Engineer", "Pune", 2, "Playwright|Python|API Testing|SQL"),
    ("Product Design Lead", "Chennai", 10, "Figma|Prototyping|Interaction Design|User Research"),
    ("Database Engineer", "Bengaluru", 7, "PostgreSQL|SQL|Python|Redis"),
    ("Mobile UI Engineer", "Mumbai", 4, "React Native|TypeScript|Accessibility|CSS"),
    ("Security Monitoring Analyst", "Hyderabad", 3, "SIEM|Linux|Incident Response|Python"),
)


def seniority(years: int) -> str:
    if years < 3:
        return "Junior"
    if years < 6:
        return "Mid"
    return "Senior" if years < 10 else "Lead"


def render(index: int, role: str, location: str, years: int, skills: list[str]) -> dict:
    first = ("Avery", "Jordan", "Riley", "Sam", "Taylor", "Jamie", "Robin", "Reese", "Casey",
             "Finley", "Kai", "Quinn", "Lennon", "Hayden", "Parker", "Blair", "Elliot", "Sidney", "Sage")
    last = ("Barker", "Bennet", "Cole", "Dawson", "Ellis", "Foster", "Gray", "Hayes", "Ingram",
            "Jones", "Klein", "Lane", "Morgan", "Nash", "Owens")
    name = f"{first[index % len(first)]} {last[index // len(first)]}"
    email = f"{name.casefold().replace(' ', '.')}@example.test"
    education = ("BSc Computer Science", "BEng Information Technology", "Diploma in Computing")[index % 3]
    old_role = "Research Assistant" if index % 4 == 0 else "Software Associate"
    roles = [role] if years < 3 else [role, old_role]
    gap = (" A six-month project gap followed that position." if index % 7 == 0 else "")
    text = (
        f"{name} | {email}\nBased in {location}.\nProfessional seniority: {seniority(years)}. "
        f"Total professional experience: {years} years.\nPrevious positions: {'; '.join(roles)}."
        f"{gap}\nTools and skills: {', '.join(skills)}.\nEducation: {education}."
    )
    return {"id": f"C{index + 1:03}", "name": name, "email": email, "text": text, "profile": {
        "skills": skills, "prior_roles": roles, "years": years, "education": education,
        "location": location, "seniority": seniority(years),
    }}


def make_resumes(random: Random) -> tuple[list[dict], list[list[str]]]:
    resumes = [render(i, role, city, years, skills.split("|"))
               for i, (role, city, years, skills) in enumerate(CORE)]
    for index in range(len(resumes), 285):
        role, skills = FAMILIES[(index + random.randrange(len(FAMILIES))) % len(FAMILIES)]
        selected = random.sample(skills, random.randint(2, min(len(skills), 7)))
        if index % 3 == 0:
            selected.append(random.choice(("Git", "Bash", "Excel", "GCP", "Jira")))
        resumes.append(render(index, role, random.choice(LOCATIONS), random.randint(1, 15), selected))
    pairs = []
    for index, source in enumerate(random.sample(resumes[30:], 15), start=286):
        profile = source["profile"]
        variant = f"{profile['prior_roles'][0]} / {source['name']}\n"
        variant += f"{profile['years']} years total | {profile['location']}\n"
        variant += " | ".join(reversed(profile["skills"])) + f"\n{profile['education']}\n"
        email = source["email"] if index % 3 else source["email"].replace("@", "+work@")
        resumes.append({**source, "id": f"C{index:03}", "email": email, "text": variant + email})
        pairs.append([source["id"], resumes[-1]["id"]])
    return resumes, pairs


def make_jobs() -> list[dict]:
    jobs = []
    ordered = [(family, level) for level in ("Mid", "Junior", "Senior", "Lead")
               for family in FAMILIES]
    for index, ((title, skills), level) in enumerate(ordered):
        years = {"Junior": 1, "Mid": 3, "Senior": 6, "Lead": 9}[level]
        required = list(skills[:3 if level == "Junior" else 4])
        preferred = list(skills[len(required):])
        title = f"{level} {title}" if level != "Mid" else title
        location = LOCATIONS[index % len(LOCATIONS)]
        text = (f"Hiring a {title} in {location}. Seniority: {level}. "
                f"Minimum {years} years of relevant work. Required: {', '.join(required)}. "
                f"Preferred: {', '.join(preferred)}. Equivalent experience is welcome.")
        jobs.append({"id": f"J{index + 1:02}", "text": text, "profile": {
            "title": title, "required_skills": required, "preferred_skills": preferred,
            "minimum_years": years, "education": None, "location": location, "seniority": level,
        }})
    return jobs


def main() -> None:
    DATA.mkdir(exist_ok=True)
    resumes, pairs = make_resumes(Random(60819))
    for name, content in (("resumes", resumes), ("jobs", make_jobs()), ("duplicates", pairs)):
        (DATA / f"{name}.json").write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")
    print(f"Generated {len(resumes)} resumes, {len(make_jobs())} jobs, and {len(pairs)} evaluation duplicate pairs.")


if __name__ == "__main__":
    main()

