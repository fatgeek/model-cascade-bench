import json,random,collections
from pathlib import Path
rng=random.Random(64219)
rows=[]
def add(cat,family,q,a,wrong):
    a=str(a); wrong=list(dict.fromkeys(str(x) for x in wrong if str(x)!=a))
    assert len(wrong)>=3,(q,a,wrong)
    choices=[a]+rng.sample(wrong,3);rng.shuffle(choices)
    rows.append(dict(id=f"{cat}-{1+sum(x['category']==cat for x in rows):03}",category=cat,family=family,question=q,choices=choices,correct_index=choices.index(a)))
def facts(s,family,pattern):
    pairs=[x.split(':') for x in s.split('|')]
    for q,a in pairs: add('knowledge',family,pattern.format(q),a,[v for k,v in pairs if v!=a])
facts("France:Paris|Germany:Berlin|Italy:Rome|Spain:Madrid|Portugal:Lisbon|Austria:Vienna|Poland:Warsaw|Norway:Oslo|Sweden:Stockholm|Finland:Helsinki|Denmark:Copenhagen|Ireland:Dublin|Iceland:Reykjavik|Greece:Athens|Czechia:Prague|Hungary:Budapest|Romania:Bucharest|Bulgaria:Sofia|Croatia:Zagreb|Serbia:Belgrade|Slovenia:Ljubljana|Slovakia:Bratislava|Estonia:Tallinn|Latvia:Riga|Lithuania:Vilnius|Ukraine:Kyiv|Turkey:Ankara|Japan:Tokyo|South Korea:Seoul|China:Beijing|Mongolia:Ulaanbaatar|Thailand:Bangkok|Vietnam:Hanoi|Cambodia:Phnom Penh|Laos:Vientiane|Malaysia:Kuala Lumpur|Philippines:Manila|India:New Delhi|Pakistan:Islamabad|Nepal:Kathmandu|Bangladesh:Dhaka|Bhutan:Thimphu|Australia:Canberra|New Zealand:Wellington|Canada:Ottawa|Mexico:Mexico City|Brazil:Brasilia|Argentina:Buenos Aires|Chile:Santiago|Peru:Lima","capital","What is the capital of {}?")
facts("Hydrogen:H|Helium:He|Lithium:Li|Beryllium:Be|Boron:B|Carbon:C|Nitrogen:N|Oxygen:O|Fluorine:F|Neon:Ne|Sodium:Na|Magnesium:Mg|Aluminium:Al|Silicon:Si|Phosphorus:P|Sulfur:S|Chlorine:Cl|Argon:Ar|Potassium:K|Calcium:Ca|Scandium:Sc|Titanium:Ti|Vanadium:V|Chromium:Cr|Manganese:Mn|Iron:Fe|Cobalt:Co|Nickel:Ni|Copper:Cu|Zinc:Zn|Gallium:Ga|Germanium:Ge|Arsenic:As|Selenium:Se|Bromine:Br|Krypton:Kr|Rubidium:Rb|Strontium:Sr|Yttrium:Y|Zirconium:Zr|Niobium:Nb|Molybdenum:Mo|Technetium:Tc|Ruthenium:Ru|Rhodium:Rh|Palladium:Pd|Silver:Ag|Cadmium:Cd|Indium:In|Tin:Sn","element","What is the chemical symbol for {}?")
facts("Pride and Prejudice:Jane Austen|1984:George Orwell|The Hobbit:J. R. R. Tolkien|Jane Eyre:Charlotte Bronte|Wuthering Heights:Emily Bronte|Great Expectations:Charles Dickens|Moby-Dick:Herman Melville|The Great Gatsby:F. Scott Fitzgerald|The Old Man and the Sea:Ernest Hemingway|Frankenstein:Mary Shelley|Dracula:Bram Stoker|The Time Machine:H. G. Wells|The Picture of Dorian Gray:Oscar Wilde|The Adventures of Tom Sawyer:Mark Twain|Little Women:Louisa May Alcott|The Secret Garden:Frances Hodgson Burnett|Treasure Island:Robert Louis Stevenson|The Call of the Wild:Jack London|Alice's Adventures in Wonderland:Lewis Carroll|The Wonderful Wizard of Oz:L. Frank Baum|The Jungle Book:Rudyard Kipling|Crime and Punishment:Fyodor Dostoevsky|War and Peace:Leo Tolstoy|The Trial:Franz Kafka|The Stranger:Albert Camus|Les Miserables:Victor Hugo|The Count of Monte Cristo:Alexandre Dumas|Madame Bovary:Gustave Flaubert|Don Quixote:Miguel de Cervantes|The Divine Comedy:Dante Alighieri|The Canterbury Tales:Geoffrey Chaucer|Paradise Lost:John Milton|Robinson Crusoe:Daniel Defoe|Gulliver's Travels:Jonathan Swift|Middlemarch:George Eliot|Tess of the d'Urbervilles:Thomas Hardy|The Scarlet Letter:Nathaniel Hawthorne|The Grapes of Wrath:John Steinbeck|Beloved:Toni Morrison|Things Fall Apart:Chinua Achebe|One Hundred Years of Solitude:Gabriel Garcia Marquez|The House of the Spirits:Isabel Allende|The Handmaid's Tale:Margaret Atwood|The Left Hand of Darkness:Ursula K. Le Guin|Dune:Frank Herbert|Fahrenheit 451:Ray Bradbury|Foundation:Isaac Asimov|Neuromancer:William Gibson|The Color Purple:Alice Walker|Invisible Man:Ralph Ellison","author","Who wrote {}?")
facts("SI unit of force:newton|SI unit of energy:joule|SI unit of power:watt|SI unit of pressure:pascal|SI unit of electric current:ampere|SI unit of electric charge:coulomb|SI unit of frequency:hertz|SI unit of resistance:ohm|SI unit of capacitance:farad|SI unit of magnetic flux:weber|SI unit of magnetic flux density:tesla|SI unit of inductance:henry|SI unit of conductance:siemens|SI unit of temperature:kelvin|SI unit of luminous intensity:candela|SI unit of amount of substance:mole|SI unit of absorbed radiation dose:gray|SI unit of radioactive activity:becquerel|SI unit of equivalent radiation dose:sievert|SI unit of catalytic activity:katal|Largest planet in the solar system:Jupiter|Planet nearest the Sun:Mercury|Planet with the shortest day:Jupiter|Planet known for the Great Red Spot:Jupiter|Planet with the highest average surface temperature:Venus|Largest moon of Saturn:Titan|Largest moon of Jupiter:Ganymede|Natural satellite of Earth:Moon|Planet with moon Triton:Neptune|Planet with moons Phobos and Deimos:Mars|Gas most abundant in Earth's atmosphere:nitrogen|Gas used by plants in photosynthesis:carbon dioxide|Gas released in oxygenic photosynthesis:oxygen|Main component of natural gas:methane|Chemical name for table salt:sodium chloride|Chemical name for baking soda:sodium bicarbonate|Organ that produces insulin:pancreas|Organ that produces bile:liver|Largest internal human organ:liver|Part of eye that controls pupil size:iris|Bone of upper arm:humerus|Bone of thigh:femur|Smallest bone in human body:stapes|Blood cells that carry oxygen:erythrocytes|Blood components primarily involved in clotting:platelets|Molecule storing hereditary information in most organisms:DNA|Cell organelle primarily producing ATP by oxidative phosphorylation:mitochondrion|Cell organelle containing chlorophyll in plants:chloroplast|Process of water vapor becoming liquid:condensation|Process of solid changing directly to gas:sublimation","science","Identify the {}.")
for i in range(200):
    a,b,c=11+i,3+i%17,2+i%9
    if i%5==0: q=f"A price of ${a*20} is reduced by {b*5}%. What is the new price in dollars?"; v=a*(20-b); family='percent'
    elif i%5==1: q=f"Solve for x: {b}x + {c} = {b*a+c}."; v=a; family='linear'
    elif i%5==2: q=f"What is the remainder when {a*b+c%b} is divided by {b}?"; v=c%b; family='remainder'
    elif i%5==3: q=f"A pump moves {a*b} liters in {b} minutes at a constant rate. How many liters in {c} minutes?"; v=a*c; family='rate'
    else: q=f"The mean of four numbers is {a}. Three are {a-b}, {a+c}, and {a+b}. What is the fourth?"; v=a-c; family='mean'
    wrong=[x for x in range(max(0,v-5),v+6) if x!=v] if family!='remainder' else [x for x in range(b+2) if x!=v]
    add('math',family,q,v,wrong)
for i in range(200):
    n=i+101; a,b,c,d=rng.sample(['Ari','Bo','Cia','Dev','Eli','Flo','Gia','Hal'],4)
    if i%5==0: q=f"Case {n}: {a} arrived before {b}. {c} arrived after {b}. {d} arrived before {a}. Who arrived first?"; v=d; w=[a,b,c]; f='order'
    elif i%5==1: q=f"Case {n}: All {a}s are {b}s. No {b}s are {c}s. Which statement must be true?"; v=f"No {a}s are {c}s"; w=[f"All {c}s are {a}s",f"All {b}s are {a}s",f"Some {a}s are {c}s"];f='deduction'
    elif i%5==2: q=f"Case {n}: A signal activates only if condition {a} holds. The signal activated. What follows?";v=f"{a} holds";w=[f"{a} does not hold",f"{b} holds",f"{a} is unknown"];f='conditional'
    elif i%5==3: q=f"Assuming consecutive differences increase by two, what comes next: {n}, {n+3}, {n+8}, {n+15}, {n+24}?";v=n+35;w=[n+33,n+34,n+36];f='sequence'
    else: q=f"Case {n}: {a}, {b}, {c}, {d} sit in one row. {a} is immediately left of {b}; {c} is immediately right of {b}. Who cannot sit in an interior seat?";v=d;w=[a,b,c];f='constraint'
    add('logic',f,q,v,w)
tickets={
'security':['Unknown device requested login approval','A phishing email asks for my password','An endpoint detected ransomware','An unfamiliar account is issuing password resets','A leaked API key was posted publicly'],
'billing':['My card was charged twice for renewal','Invoice lists a service we canceled','The subscription price differs from the contract','I need a refund for a duplicate payment','A tax amount on the bill looks wrong'],
'network':['Gateway cannot reach internet but LAN works','DNS lookups time out on every machine','Wireless clients cannot obtain DHCP leases','Packets are lost between two office routers','A switch uplink is flapping'],
'hardware':['Laptop fan rattles and stops spinning','Monitor power supply emits a burning smell','A keyboard has physically broken keys','A disk reports uncorrectable media errors','A swollen battery is lifting the laptop case'],
'access':['I lack permission to a shared folder','My account cannot open an authorized project','I need membership of an existing access group','A colleague has read-only rights but needs edit rights','A required role is missing from my account'],
'software':['Desktop app crashes on PDF export','Spreadsheet program freezes when sorting cells','A browser extension fails after its update','A report generator formats decimals incorrectly','The installed editor displays a blank toolbar'],
'backup':['Nightly backup stopped creating restore points','A restore job cannot read its backup archive','The backup retention job removed too many snapshots','Scheduled backup never starts','Backup verification reports checksum errors'],
'request':['Please install approved spreadsheet software','Please provision a new standard laptop','Please set up a new meeting room display','Please deploy an approved printer driver','Please configure a new employee workstation']}
for i in range(200):
    k=list(tickets)[i%8]; v=tickets[k][(i//8)%5]; site=['warehouse','office','lab','branch','studio'][i//40]
    add('classification','it_ticket',f"Classify ticket {1000+i} from the {site}: {v}.",k,[x for x in tickets if x!=k])
for i in range(200):
    n=1000+i; qty=2+i%19; price=17+i%31; day=1+i%28;vendor=['Aster','Birch','Cedar','Delta','Elm'][i%5]
    doc=f"Invoice INV-{n} from {vendor}; order PO-{n+500}; issued 2026-11-{day:02}; quantity {qty}; unit price USD {price}; shipping USD 9; total USD {qty*price+9}."
    fields=[('invoice number',f'INV-{n}',[f'PO-{n+500}',f'INV-{n+1}',f'INV-{n-1}']),('purchase order',f'PO-{n+500}',[f'INV-{n}',f'PO-{n+501}',f'PO-{n+499}']),('quantity',qty,[qty+1,qty+2,qty+3]),('unit price in dollars',price,[price+1,price+2,price+3]),('total in dollars',qty*price+9,[qty*price,qty*price+8,qty*price+10])]
    f,a,w=fields[i%5];add('extraction','invoice',f"{doc} What is the {f}?",a,w)
for cat in ['knowledge','math','logic','classification','extraction']:
    group=[x for x in rows if x['category']==cat];assert len(group)==200
    rng.shuffle(group)
    for i,x in enumerate(group):x['split']='calibration' if i<40 else 'test'
assert len(rows)==len({x['id'] for x in rows})==len({x['question'] for x in rows})==1000
Path('data').mkdir(exist_ok=True)
Path('data/questions.jsonl').write_text(''.join(json.dumps(x)+'\n' for x in rows))
print(collections.Counter((x['category'],x['split']) for x in rows))
