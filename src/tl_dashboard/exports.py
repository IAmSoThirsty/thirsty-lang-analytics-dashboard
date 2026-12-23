"""Actual PDF and Excel documents from the current filtered aggregate."""
from io import BytesIO

from openpyxl import Workbook
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen.canvas import Canvas

from .core import METRICS

HEAD=["Orders","Units","Revenue cents"]


def pdf(report):
    output=BytesIO()
    canvas=Canvas(output,pagesize=letter,invariant=1,pageCompression=1)
    title=report["view"]["title"]
    canvas.setTitle(title)
    canvas.setFont("Helvetica-Bold",18)
    canvas.drawString(52,740,title)
    canvas.setFont("Helvetica",11)
    canvas.drawString(52,718,f"Revision: {report['revision']}   Category: {report['view']['category']}")
    labels="  |  ".join(f"{label}: {report['total'][k]}" for k,label in zip(METRICS,HEAD))
    canvas.drawString(52,689,labels)
    canvas.setFont("Helvetica-Bold",12)
    canvas.drawString(52,663,"Day")
    for x,label in zip((225,310,395),HEAD):
        canvas.drawString(x,663,label)
    canvas.setFont("Helvetica",11)
    for i,(day,values) in enumerate(sorted(report["daily"].items())):
        y=644-i*15
        canvas.drawString(52,y,day)
        for x,key in zip((225,310,395),METRICS):
            canvas.drawString(x,y,str(values[key]))
    canvas.showPage()
    canvas.save()
    return output.getvalue()


def xlsx(report):
    output=BytesIO()
    book=Workbook()
    meta=book.active
    meta.title="Summary"
    meta.append(["View","Revision","Category",*HEAD])
    meta.append([report["view"]["title"],report["revision"],report["view"]["category"],
                 *(report["total"][k] for k in METRICS)])
    for sheet,first,values in [("Daily","Day",report["daily"]),("Categories","Category",report["groups"])]:
        tab=book.create_sheet(sheet)
        tab.append([first,*HEAD])
        for label,m in sorted(values.items()):
            tab.append([label,*(m[k] for k in METRICS)])
        tab.freeze_panes="B2"
        tab.column_dimensions["A"].width=18
    book.save(output)
    book.close()
    return output.getvalue()
