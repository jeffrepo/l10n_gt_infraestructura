# -*- coding: utf-8 -*-

from odoo import fields, models

class UoM(models.Model):
    _inherit = 'uom.uom'

    old_id = fields.Integer(string="Antiguo id", copy=False, readonly=True)