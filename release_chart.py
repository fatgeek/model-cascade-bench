"""Render the RC4 cost/accuracy chart from aggregate scores, without journals."""
import json
import math
from pathlib import Path


def draw_chart(output, metrics):
    from PIL import Image, ImageDraw, ImageFont

    # Layout coordinates are in logical pixels. Supersample strokes and markers.
    scale = 4
    width, height = 960, 646
    ink, muted, grid = '#edf5fb', '#aac2d1', '#264357'
    cyan, amber, other = '#79dedc', '#ffb376', '#91a8ca'
    navy = '#0b1c2e'
    image = Image.new('RGB', (width * scale, height * scale), navy)
    draw = ImageDraw.Draw(image)
    fonts = Path('/usr/share/fonts/truetype/liberation')

    def pos(x, y):
        return round(x * scale), round(y * scale)

    def line(points, color, weight=1):
        draw.line([pos(*xy) for xy in points], fill=color, width=round(scale * weight))

    def text(x, y, value, size=17, color=ink, bold=False, anchor='lm'):
        style = 'Bold' if bold else 'Regular'
        font = ImageFont.truetype(str(fonts/f'LiberationSans-{style}.ttf'), round(size*scale))
        draw.text(pos(x, y), value, font=font, fill=color, anchor=anchor,
                  stroke_width=scale*2 if 160 <= y < 530 else 0, stroke_fill=navy)

    def marker(x, y, kind):
        if kind == 'single':
            draw.rounded_rectangle([pos(x-7,y-7),pos(x+7,y+7)], radius=scale*2,
                                   fill=cyan, outline=navy, width=scale*2)
        elif kind == 'finalist':
            vertices = [(x,y-10),(x+10,y),(x,y+10),(x-10,y)]
            draw.polygon([pos(*v) for v in vertices], fill=amber)
            line([*vertices,vertices[0]],navy,1.5)
        else:
            draw.ellipse([pos(x-4.4,y-4.4),pos(x+4.4,y+4.4)], fill=navy,
                         outline=other,width=scale*2)

    scores, pairs = metrics['standalone'], metrics['ordered_pairs']
    finalists = metrics['finalists']
    primary = finalists['cheapest']['test']
    fallback = finalists['highest_accuracy']['test']
    baseline = scores[metrics['calibration_baseline']]
    if (metrics['calibration_baseline'] != 'or-gptoss'
            or finalists['cheapest']['policy'] != dict(primary='jev', backup='or-haiku', cutoff=.70)
            or finalists['highest_accuracy']['policy'] != dict(primary='or-haiku', backup='jev', cutoff=None)):
        raise ValueError('Check the RC4 callouts against the selected policies')
    n = primary['n']
    savings = 1 - primary['usd']/baseline['usd']

    # The contour motif echoes the README banner, outside the plotting area.
    for i in range(21):
        curve = []
        for x in range(535,width+1,2):
            t = (x-535)/(width-535)
            y = 54 + (i-10)*(.35+1.7*t) + 15*math.sin(7*t) - 17*math.sin(11*t+.06*i)
            curve.append((x,y))
        line(curve, '#214258' if i!=10 else '#487e8e', .8)
    text(40,40,'Accuracy vs. inference cost',34,ink,True)
    text(41,82,f'{n} held-out questions   ·   {len(scores)} models   ·   {len(pairs)} ordered pairs',18,muted)
    line([(40,113),(920,113)],'#345266')

    left,right,top,bottom = 86,906,176,530

    def point(score):
        cents, accuracy = 100*score['usd'], score['accuracy']
        if score['n'] != n or not (0 <= cents <= 6 and .7 <= accuracy <= 1):
            raise ValueError('Review the RC4 chart scale and labels for the new scores')
        return left+(right-left)*cents/6, top+(bottom-top)*(1-accuracy)/.3

    for tick in range(7):
        x = left + (right-left)*tick/6
        line([(x,top),(x,bottom)],'#1b3448')
        text(x,bottom+24,f'{tick}¢',16,muted,anchor='mm')
    for pct in range(70,101,5):
        y = top+(bottom-top)*(100-pct)/30
        line([(left,y),(right,y)],grid)
        text(left-15,y,f'{pct}%',16,muted,anchor='rm')
    text(left,145,'ACCURACY',14,muted,True)
    text((left+right)/2,585,f'Total inference cost for {n} questions (US cents)',17,muted,anchor='mm')

    chosen = [entry['policy'] for entry in finalists.values()]
    for row in pairs:
        if row['policy'] not in chosen:
            marker(*point(row['test']), 'pair')
    for key,score in scores.items():
        x,y = point(score)
        marker(x,y,'single')
        if key == 'or-gptoss':
            continue
        name,dx,dy = {
            'jev': ('Jev', 15, 0),
            'or-haiku': ('Claude Haiku', 15, 0),
            'or-gemini': ('Gemini Flash Lite', -15, 0),
            'or-qwen': ('Qwen4 35B', 15, 4),
            'or-mistral': ('Mistral Small', 15, 0),
        }[key]
        text(x+dx,y+dy,name,17,cyan,True,'lm' if dx>0 else 'rm')

    def detail(score):
        return f"{score['correct']} correct   ·   {100*score['usd']:.2f}¢"

    x,y = point(primary)
    bx,by = point(baseline)
    fx,fy = point(fallback)
    # Compare horizontal distances only. The dotted guides mark actual costs.
    for cx,cy in [(x,y),(bx,by)]:
        for yy in range(round(cy)+16,bottom,7):
            line([(cx,yy),(cx,yy+2)],'#486173',1)
    marker(x,y,'finalist')
    marker(fx,fy,'finalist')
    text(x-23,y-10,'Jev → Haiku',20,amber,True,'rm')
    text(x-23,y+15,detail(primary),16,ink,False,'rm')
    line([(fx+6,fy-8),(fx+25,fy-27),(right,fy-27)],amber,1.2)
    text(right,fy-44,'Haiku → Jev',18,amber,True,'rm')
    line([(bx-7,by+6),(bx-25,by+24),(bx-36,by+24)],cyan,1.2)
    text(bx-43,by+26,'GPT-OSS 120B',18,cyan,True,'rm')
    text(bx-43,by+49,detail(baseline),16,ink,False,'rm')
    center = (x+bx)/2
    line([(bx-16,y),(center+78,y)],amber,1.5)
    line([(center-78,y),(x+19,y)],amber,1.5)
    line([(x+26,y-5),(x+19,y),(x+26,y+5)],amber,1.5)
    text(center,y,f'{savings:.1%} lower cost',17,amber,True,'mm')

    for x,kind,title in [(48,'single','Standalone'),(206,'finalist','Selected routes'),(400,'pair','Other routes')]:
        marker(x,616,kind)
        text(x+16,616,title,16,ink)
    text(right,616,'Some routes overlap.',15,muted,anchor='rm')
    image.resize((width*2,height*2), Image.Resampling.LANCZOS).save(output)


if __name__ == '__main__':
    directory = Path(__file__).resolve().parent/'release-rc4'
    draw_chart(directory/'tradeoffs.png',json.loads((directory/'metrics.json').read_text()))
