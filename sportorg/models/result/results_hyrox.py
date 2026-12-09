import csv

from sportorg.common.otime import OTime
from sportorg.models.memory import ResultSportident

class HyroxRes:

    def __init__(self):
        self.card = ""
        self.name = ""
        self.surname = 1.0
        self.group = ""
        self.start_time = OTime()
        self.time = []
        self.place = []
        self.diff = []
        self.lap = 0
        self.stage = 0

    def __lt__(self, other):
        return self.time[-1] + self.start_time > other.time[-1] + other.start_time

    def get_time_pos(self, pos):
        if len(self.time) > pos:
            return self.time[pos]
        return OTime(hour=23,minute=59,sec=59)

def generate_hyrox_csv(results):

    lap_timeout = OTime(minute=2)
    lap_mintime= OTime(sec=20)

    # fill the dict
    res_dict = {}

    for res in results:
        if not isinstance(res, ResultSportident):
            continue

        if not res.person:
            continue

        bib = res.person.bib
        time = res.splits[0].time

        if bib not in res_dict:
            cur_obj = HyroxRes()
            cur_obj.card = res.card_number
            cur_obj.bib = bib
            cur_obj.name =  res.person.name
            cur_obj.surname = res.person.surname
            cur_obj.group =  res.person.group.name
            cur_obj.start_time = res.person.start_time

            res_dict[bib] = cur_obj

        cur_obj = res_dict[bib]
        cur_obj.time.append(time - cur_obj.start_time)

    laps_in_stage = 5

    # remove extra laps, add missed
    for cur_obj in res_dict.values():

        cur_obj.time = sorted(cur_obj.time)
        time_list = cur_obj.time

        i = 0
        while len(time_list) - 1 > i:

            if time_list[i+1] - time_list[i] < lap_timeout:
                # correct lap
                if cur_obj.lap < laps_in_stage - 1:
                    cur_obj.lap += 1
                else:
                    # remove extra lap (e.g. 6,7 lap in stage)
                    time_list.remove(time_list[i + 1])
                    i -= 1
            else:
                # new stage
                while cur_obj.lap < laps_in_stage - 1:
                    # add missed lap
                    time_list.insert(i+1, time_list[i + 1])
                    i += 1
                    cur_obj.lap += 1

                cur_obj.lap = 0
                cur_obj.stage += 1

            i += 1

    res_list = res_dict.values()

    # set places
    for i in range(40):
        res_list = sorted(res_list, key=lambda x: x.group + x.get_time_pos(i).to_str())
        cur_group = ''
        cur_place = 1
        similar_places = 0
        cur_res = OTime(0)
        cur_leader =  OTime(0)
        for j in range(len(res_list)):
            if len(res_list[j].time) <= i:
                continue

            if cur_group != res_list[j].group:
                # group changed
                cur_place = 1
                similar_places = 0
                cur_group = res_list[j].group
                cur_res = res_list[j].time[i]
                cur_leader = res_list[j].time[i]
            else:
                if cur_res == res_list[j].time[i]:
                    similar_places += 1
                else:
                    cur_place += similar_places + 1
                    similar_places = 0
                    cur_res = res_list[j].time[i]

            res_list[j].place.append(cur_place)
            res_list[j].diff.append(res_list[j].time[i] - cur_leader)

        if cur_leader == OTime(0):
            break

    # sort by last time

    res_list = sorted(res_dict.values())

    # output csv

    # Column headers
    fields = ['ФИО', 'Круг', 'Группа', 'Время', 'Место', 'Отставание', 'Номер', 'Этап']

    # Data rows
    rows = []
    for cur_obj in res_list:
        row = [
            str(cur_obj.surname + " " + cur_obj.name)[:30],
            str(cur_obj.lap + 1),
            cur_obj.group,
            cur_obj.time[-1].to_str(),
            cur_obj.place[-1],
            cur_obj.diff[-1],
            cur_obj.bib,
            str(cur_obj.stage + 1)
        ]
        rows.append(row)

    # Writing to a CSV file
    with open('C:\\hyrox\\hyrox.csv', 'w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(fields)     # Write header
        writer.writerows(rows)