import csv

from sportorg.common.otime import OTime
from sportorg.libs.template.template import to_hhmmss
from sportorg.models.memory import ResultSportident

class HyroxRes:

    def __init__(self):
        self.card = ""
        self.name = ""
        self.surname = 1.0
        self.group = ""
        self.start_time = OTime()
        self.time = []
        self.places = []
        self.lap = 0
        self.stage = 0

    def __lt__(self, other):
        return self.time[-1] + self.start_time > other.time[-1] + other.start_time

def generate_hyrox_csv(results):

    lap_timeout = OTime(minute=2)
    lap_mintime= OTime(sec=20)

    # fill the dict
    res_dict = {}

    for res in results:
        if not isinstance(res, ResultSportident):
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
        time_list = cur_obj.time
        time_list = sorted(time_list)

        for i in range(len(time_list) - 1):
            if time_list[i+1] - time_list[i] < lap_timeout:
                # correct lap
                if cur_obj.lap < laps_in_stage:
                    cur_obj.lap += 1
                else:
                    # remove extra lap (e.g. 6,7 lap in stage)
                    time_list.remove(i)
                    i -= 1
            else:
                # new stage
                while cur_obj.lap < laps_in_stage - 1:
                    # add missed lap
                    time_list.insert(i, time_list[i + 1])
                    i += 1
                    cur_obj.lap += 1

                cur_obj.lap = 0
                cur_obj.stage += 1

    # sort by last time

    res_dict = dict(sorted(res_dict.items()))

    # output csv

    # Column headers
    fields = ['Name', 'Bib', 'Time', 'Lap']

    # Data rows
    rows = []
    for cur_obj in res_dict.values():
        row = [cur_obj.surname + " " + cur_obj.name, cur_obj.bib, cur_obj.time[-1].to_str(), str(cur_obj.lap)]
        rows.append(row)

    # Writing to a CSV file
    with open('C:\\hyrox\\hyrox.csv', 'w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(fields)     # Write header
        writer.writerows(rows)