# Odoo 19 Community with the Care add-ons and the open source payroll they build on
FROM odoo:19

USER root
COPY requirements.txt /tmp/requirements.txt
RUN pip3 install --no-cache-dir --break-system-packages --ignore-installed -r /tmp/requirements.txt

# OCA payroll (LGPL-3), pinned: care_payroll works around the behaviour of this version
ARG OCA_PAYROLL=29747b30e9af4405741f19a59595e44f35af47f0
ADD https://codeload.github.com/OCA/payroll/tar.gz/${OCA_PAYROLL} /tmp/payroll.tar.gz
RUN mkdir -p /mnt/oca/payroll \
    && tar -xzf /tmp/payroll.tar.gz -C /mnt/oca/payroll --strip-components=1 \
    && rm /tmp/payroll.tar.gz /tmp/requirements.txt

COPY --chown=odoo:odoo . /mnt/extra-addons
COPY docker/odoo.conf /etc/odoo/odoo.conf
USER odoo
