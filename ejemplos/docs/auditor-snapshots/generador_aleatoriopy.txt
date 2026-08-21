import os
import random
from fpdf import FPDF

# 1. Crear la carpeta
carpeta = "./hojas_de_vida"
os.makedirs(carpeta, exist_ok=True)

# 2. Listas de datos para hacer combinaciones aleatorias
nombres = ["Carlos", "Maria", "Juan", "Ana", "Luis", "Elena", "Pedro", "Sofia", "Diego", "Laura"]
apellidos = ["Gomez", "Rodriguez", "Perez", "Fernandez", "Lopez", "Martinez", "Sanchez", "Ramirez", "Torres"]

# Dividimos las tecnologías por categorías
tech_python = ["Python", "FastAPI", "Pandas", "Streamlit", "PyPDF", "Gemini API", "LangChain", "RAG", "n8n"]
tech_web = ["JavaScript", "Node.js", "Express", "HTML", "CSS", "React"]
tech_db = ["PostgreSQL", "MongoDB", "SQL", "MySQL"]
tech_otros = ["Java", "C++", "C#", "Docker", "Git", "Linux", "AWS"]

soft_skills_pool = ["Liderazgo", "Trabajo en equipo", "Comunicacion asertiva", "Resolucion de problemas", "Pensamiento analitico", "Ingles B1", "Adaptabilidad"]

# 3. Función para generar el contenido de 1 CV aleatorio
def generar_contenido_aleatorio():
    nombre_completo = f"{random.choice(nombres)} {random.choice(apellidos)}"
    
    # 50% de probabilidad de que el candidato sepa Python
    sabe_python = random.choice([True, False])
    
    # Construimos su lista de habilidades técnicas
    habilidades = []
    if sabe_python:
        # Si sabe Python, le ponemos entre 2 y 5 librerías de Python
        habilidades.extend(random.sample(tech_python, k=random.randint(2, 5)))
        habilidades.extend(random.sample(tech_web, k=random.randint(0, 2))) # un poco de web
    else:
        # Si no sabe Python, es de otro lenguaje
        habilidades.extend(random.sample(tech_otros, k=random.randint(2, 4)))
        habilidades.extend(random.sample(tech_web, k=random.randint(1, 3)))
        
    # Todos saben alguna base de datos
    habilidades.extend(random.sample(tech_db, k=random.randint(1, 2)))
    
    # Habilidades blandas aleatorias (entre 3 y 5)
    soft_skills = random.sample(soft_skills_pool, k=random.randint(3, 5))
    
    # Armamos el texto final
    contenido = f"""{nombre_completo.upper()} - DESARROLLADOR DE SOFTWARE
Contacto: {nombre_completo.lower().replace(' ', '.')}@email.com

PERFIL PROFESIONAL:
Desarrollador de software con experiencia creando soluciones tecnologicas.

HABILIDADES TECNICAS:
- {', '.join(habilidades)}

HABILIDADES BLANDAS:
- {', '.join(soft_skills)}
"""
    return f"{carpeta}/CV_{nombre_completo.replace(' ', '_')}.pdf", contenido


# 4. Generamos 5 PDFs únicos
for _ in range(5):
    nombre_archivo, texto_contenido = generar_contenido_aleatorio()
    
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)

    for linea in texto_contenido.split("\n"):
        pdf.cell(0, 8, text=linea.strip(), new_x="LMARGIN", new_y="NEXT")

    pdf.output(nombre_archivo)
    print(f"✅ Generado: {nombre_archivo}")

printa("\n¡5 CVs aleatorios creados exitosamente!")