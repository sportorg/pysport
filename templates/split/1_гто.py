{%raw %}res = {% endraw %}{{result}}
{%raw %}person = {% endraw %}{{person}}
{%raw %}group = {% endraw %}{{group}}
{%raw %}
code_run = '73'
code_start = '75'
code_end = '76'
 

stage = ['Лыжи',
         'Толкание саней',
         'Тяга саней',
         'Бёрпи',
         'Гребля',
         'Гири',
         'Выпады',
         'Мячи',
         ]
 
    
count_run = 5
groups_3_laps = ['Новички Девушки',
         'Новчики мужчины',
         'Тюмень 440 Девушки',
         'Тюмень 440 Мужчины',
         'Новчики',
         ]
if group["name"].strip() in groups_3_laps:
    count_run = 3
 
penalty = 60 * 30
 
def mmss(ms: int):
    m = ms // 1000 % 3600 // 60
    s = ms // 1000 % 60
    return ("0" + str(m))[-2:] + ":" +  ("0" + str(s))[-2:]
 
def hhmmss(ms: int):
    h = ms // 1000 // 3660
    m = ms // 1000 % 3600 // 60
    s = ms // 1000 % 60
    return ("0" + str(h))[-2:] + ":" + ("0" + str(m))[-2:] + ":" +  ("0" + str(s))[-2:]
 
def mprint(s:str):
    print(str(s) + "<br>")
       

def mprint2(s:str):
    print("<h2>" + str(s) + "</h2><br>")
    
    
def mprint3(s:str):
    print("<b>" + str(s) + "</b><br>")
     
 
#mprint(res)
mprint2(group["name"] + ': ' + person["surname"] + ' ' + person["name"])
mprint('Номер участника: ' + str(person['bib']))
mprint('Номер чипа: ' + str(res['card_number']))
 
stage_index = 0
run_index = 0
run_sum = 0
# mprint("Бег " + str(stage_index + 1))
ind = 0
missed_laps = 0
for i in res['splits']:
    # mprint(i)
    ind += 1 
    # mprint(str(ind))
    
    code = i['code']
    # if(i['leg_time']):
    #     mprint(mmss(i['leg_time']) + ' ' + hhmmss(i['time']) + ' ' + str(i['leg_place']))
    if code == code_run:
        run_index += 1

    if code == code_start and i['leg_time']:  # i['leg_time'] нужно для исключения лишних проходов ворот
        #mprint("___________________________")
        mprint3("Бег " + str(stage_index + 1) + ", пройдено кругов:" + str(run_index))
        mprint(mmss(i['leg_time']) + ' ' + hhmmss(i['time']) + ' ' + str(i['leg_place']))
        if run_index < count_run:
            mprint("Пройдено недостаточно кругов")
            missed_laps += count_run - run_index
        stage_index += 1
        run_sum = 0
        
        mprint3("Этап " + str(stage_index) + ": " + stage[stage_index - 1])
        run_index = 0
    if code == code_end and i['leg_time']:
        if (i['leg_time']) or 1==1:
            mprint(mmss(i['leg_time']) + ' ' + hhmmss(i['time']) + ' ' + str(i['leg_place']))
    #     mprint("Бег " + str(stage_index + 1))
 
mprint(mmss(res['finish_time'] - res['splits'][-1]['time']) + ' ' + hhmmss(res['finish_time']))
mprint('')
mprint( 'Финиш:     ' + hhmmss(res['finish_msec']))
mprint( 'Старт:     ' + hhmmss(res['start_msec']))
mprint3( 'Результат: ' + res['result'])
mprint3( 'Место: ' + str(res['place']))

if missed_laps> 0:
    mprint( 'пропущено кругов:    ' + str(missed_laps))
    mprint( 'штраф по кругам:    ' + hhmmss(missed_laps * 5 * 60 * 1000))

if 'penalty_time' in res:
    mprint( 'Текущий штраф:     ' + hhmmss(res['penalty_time']))
 
{% endraw %}